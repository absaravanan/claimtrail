from __future__ import annotations

import inspect
import json
import logging
import re
import threading
import tomllib
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, get_args, get_origin

from pydantic.errors import PydanticInvalidForJsonSchema
from sqlalchemy.exc import IntegrityError, ProgrammingError, SQLAlchemyError
from sqlalchemy.orm import Session

from cruds.db import (
    AgentDefinition,
    AgentRuntimeKind,
    AgentToolAssignment,
    SessionLocal,
    ToolCatalog,
    ToolCatalogType,
)


logger = logging.getLogger(__name__)

_SEEDED_AGENT_TEMPLATE_DIR = (
    Path(__file__).resolve().parents[1] / "seed_data" / "agents"
)
_SEEDED_AGENT_FRONTMATTER_DELIMITER = "+++"
_SEEDED_META_TRANSIENT_KEYS = {"seed_file"}


@dataclass(frozen=True)
class SeededAgentTemplate:
    file_path: Path
    agent_id: str
    name: str
    slug: str
    description: str
    prompt: str
    runtime_kind: str
    request_model_key: str
    message_name: str
    structured_response_key: str | None
    structured_response_source_key: str | None
    structured_response_default: Any
    allow_background_run: bool
    show_in_supervisor: bool
    is_active: bool
    is_public: bool
    tool_ids: tuple[str, ...]
    meta: dict[str, Any]


@dataclass(frozen=True)
class ToolCatalogDefinition:
    tool_id: str
    name: str
    description: str
    tool_type: str
    source_key: str | None
    is_active: bool
    meta: dict[str, Any]
    input_schema: Any | None = None
    output_schema: Any | None = None
    output_type: str | None = None
    schema_source: str | None = None


@dataclass(frozen=True)
class AgentRuntimeDefinition:
    agent_id: str
    name: str
    slug: str
    description: str
    prompt: str
    runtime_kind: str
    request_model_key: str
    message_name: str
    structured_response_key: str | None
    structured_response_source_key: str | None
    structured_response_default: Any
    allow_background_run: bool
    show_in_supervisor: bool
    is_active: bool
    is_public: bool
    tool_ids: tuple[str, ...]
    updated_at: Any | None
    meta: dict[str, Any]


@dataclass(frozen=True)
class AgentCacheSnapshot:
    agents: tuple[AgentRuntimeDefinition, ...]
    by_id: dict[str, AgentRuntimeDefinition]
    tools_by_agent: dict[str, tuple[ToolCatalogDefinition, ...]]
    tool_catalog: tuple[ToolCatalogDefinition, ...]


@dataclass(frozen=True)
class AgentCacheState:
    agent_count: int
    tool_catalog_count: int
    assignment_count: int
    latest_agent_update: str | None
    latest_tool_catalog_update: str | None
    latest_assignment_update: str | None


@dataclass(frozen=True)
class _CodeToolSpec:
    tool_id: str
    name: str
    description: str
    tool_type: str
    source_key: str | None = None
    is_active: bool = True
    meta: dict[str, Any] | None = None


_EMPTY_CACHE = AgentCacheSnapshot(
    agents=(),
    by_id={},
    tools_by_agent={},
    tool_catalog=(),
)
_EMPTY_CACHE_STATE = AgentCacheState(
    agent_count=0,
    tool_catalog_count=0,
    assignment_count=0,
    latest_agent_update=None,
    latest_tool_catalog_update=None,
    latest_assignment_update=None,
)
_agent_cache = _EMPTY_CACHE
_agent_cache_state = _EMPTY_CACHE_STATE
_agent_cache_lock = threading.Lock()
_tool_contract_cache: dict[str, dict[str, Any]] = {}
_tool_contract_cache_lock = threading.Lock()


def _normalize_string(value: Any) -> str:
    return str(value or "").strip()


def _normalize_string_list(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        item_value = _normalize_string(item)
        if not item_value or item_value in seen:
            continue
        normalized.append(item_value)
        seen.add(item_value)
    return tuple(normalized)


def _normalize_seeded_meta(meta: dict[str, Any] | None, *, file_name: str) -> dict[str, Any]:
    normalized = {
        key: value
        for key, value in (meta or {}).items()
        if key not in _SEEDED_META_TRANSIENT_KEYS
    }
    normalized["seeded"] = True
    normalized["seed_file"] = file_name
    return normalized


def slugify_agent_name(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", _normalize_string(value).lower()).strip("-")
    return normalized or f"agent-{uuid.uuid4().hex[:8]}"


def _seeded_agent_file_stem(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", _normalize_string(value).lower()).strip("_")
    return normalized or f"agent_{uuid.uuid4().hex[:8]}"


def _split_seeded_agent_document(document: str) -> tuple[dict[str, Any], str]:
    prefix = f"{_SEEDED_AGENT_FRONTMATTER_DELIMITER}\n"
    if not document.startswith(prefix):
        raise ValueError(
            "Seeded agent files must start with TOML frontmatter delimited by +++"
        )
    end_marker = f"\n{_SEEDED_AGENT_FRONTMATTER_DELIMITER}\n"
    end_index = document.find(end_marker, len(prefix))
    if end_index == -1:
        raise ValueError("Seeded agent frontmatter is missing the closing delimiter")
    frontmatter_text = document[len(prefix):end_index]
    body = document[end_index + len(end_marker):].lstrip("\n")
    frontmatter = tomllib.loads(frontmatter_text)
    if not isinstance(frontmatter, dict):
        raise ValueError("Seeded agent frontmatter must parse into a table")
    return frontmatter, body


def _load_seeded_agent_template(path: Path) -> SeededAgentTemplate:
    frontmatter, prompt = _split_seeded_agent_document(path.read_text(encoding="utf-8"))
    agent_id = _normalize_string(frontmatter["agent_id"])
    name = _normalize_string(frontmatter.get("name") or agent_id)
    slug = slugify_agent_name(frontmatter.get("slug", name))
    return SeededAgentTemplate(
        file_path=path,
        agent_id=agent_id,
        name=name,
        slug=slug,
        description=_normalize_string(frontmatter.get("description", "")),
        prompt=prompt.rstrip() + "\n" if prompt else "",
        runtime_kind=_normalize_string(frontmatter.get("runtime_kind", "direct")) or "direct",
        request_model_key=_normalize_string(frontmatter.get("request_model_key", "conversation")) or "conversation",
        message_name=_normalize_string(frontmatter.get("message_name", agent_id)) or agent_id,
        structured_response_key=_normalize_string(frontmatter.get("structured_response_key")) or None,
        structured_response_source_key=_normalize_string(frontmatter.get("structured_response_source_key")) or None,
        structured_response_default=frontmatter.get("structured_response_default"),
        allow_background_run=bool(frontmatter.get("allow_background_run", False)),
        show_in_supervisor=bool(frontmatter.get("show_in_supervisor", True)),
        is_active=bool(frontmatter.get("is_active", True)),
        is_public=bool(frontmatter.get("is_public", False)),
        tool_ids=_normalize_string_list(frontmatter.get("tool_ids", [])),
        meta=_normalize_seeded_meta(frontmatter.get("meta"), file_name=path.name),
    )


def load_seeded_agents() -> list[SeededAgentTemplate]:
    if not _SEEDED_AGENT_TEMPLATE_DIR.exists():
        return []
    return [
        _load_seeded_agent_template(path)
        for path in sorted(_SEEDED_AGENT_TEMPLATE_DIR.glob("*.md"))
    ]


def get_seeded_agent_template(agent_id: str) -> SeededAgentTemplate | None:
    for template in load_seeded_agents():
        if template.agent_id == agent_id:
            return template
    return None


def _toml_literal(value: Any) -> str:
    if value is None:
        return "\"\""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        raise TypeError("Dict values must be serialized under a TOML table")
    return json.dumps(value, ensure_ascii=False)


def _serialize_seeded_agent_template(template: SeededAgentTemplate) -> str:
    lines = [
        _SEEDED_AGENT_FRONTMATTER_DELIMITER,
        f"agent_id = {_toml_literal(template.agent_id)}",
        f"name = {_toml_literal(template.name)}",
        f"slug = {_toml_literal(template.slug)}",
        f"description = {_toml_literal(template.description)}",
        f"runtime_kind = {_toml_literal(template.runtime_kind)}",
        f"request_model_key = {_toml_literal(template.request_model_key)}",
        f"message_name = {_toml_literal(template.message_name)}",
        f"structured_response_key = {_toml_literal(template.structured_response_key)}",
        f"structured_response_source_key = {_toml_literal(template.structured_response_source_key)}",
        f"structured_response_default = {_toml_literal(template.structured_response_default)}",
        f"allow_background_run = {_toml_literal(template.allow_background_run)}",
        f"show_in_supervisor = {_toml_literal(template.show_in_supervisor)}",
        f"is_active = {_toml_literal(template.is_active)}",
        f"is_public = {_toml_literal(template.is_public)}",
        f"tool_ids = {_toml_literal(list(template.tool_ids))}",
    ]
    file_meta = {
        key: value
        for key, value in template.meta.items()
        if key not in _SEEDED_META_TRANSIENT_KEYS
    }
    if file_meta:
        lines.append("")
        lines.append("[meta]")
        for key in sorted(file_meta):
            lines.append(f"{key} = {_toml_literal(file_meta[key])}")
    lines.extend(
        [
            _SEEDED_AGENT_FRONTMATTER_DELIMITER,
            "",
            template.prompt.rstrip(),
            "",
        ]
    )
    return "\n".join(lines)


def write_seeded_agent_template(template: SeededAgentTemplate) -> None:
    template.file_path.parent.mkdir(parents=True, exist_ok=True)
    template.file_path.write_text(
        _serialize_seeded_agent_template(template),
        encoding="utf-8",
    )


def build_seeded_agent_template_from_db(
    *,
    agent: AgentDefinition,
    tool_rows: list[AgentToolAssignment],
    tool_lookup: dict[str, ToolCatalog],
    file_path: Path,
) -> SeededAgentTemplate:
    tool_ids = sorted(
        row.tool_id
        for row in tool_rows
        if row.tool_id in tool_lookup and tool_lookup[row.tool_id].is_active
    )
    return SeededAgentTemplate(
        file_path=file_path,
        agent_id=agent.agent_id,
        name=agent.name,
        slug=agent.slug,
        description=agent.description,
        prompt=agent.prompt.rstrip() + "\n" if agent.prompt else "",
        runtime_kind=agent.runtime_kind.value,
        request_model_key=agent.request_model_key,
        message_name=agent.message_name,
        structured_response_key=agent.structured_response_key,
        structured_response_source_key=agent.structured_response_source_key,
        structured_response_default=agent.structured_response_default,
        allow_background_run=agent.allow_background_run,
        show_in_supervisor=agent.show_in_supervisor,
        is_active=agent.is_active,
        is_public=agent.is_public,
        tool_ids=tuple(tool_ids),
        meta=_normalize_seeded_meta(agent.meta, file_name=file_path.name),
    )


def _resolve_seeded_agent_file_path(agent: AgentDefinition) -> Path:
    existing_template = get_seeded_agent_template(agent.agent_id)
    if existing_template is not None:
        return existing_template.file_path
    existing_seed_file = (agent.meta or {}).get("seed_file")
    if isinstance(existing_seed_file, str) and existing_seed_file.strip():
        return _SEEDED_AGENT_TEMPLATE_DIR / Path(existing_seed_file).name
    preferred_stem = _seeded_agent_file_stem(agent.slug or agent.name or agent.agent_id)
    preferred_path = _SEEDED_AGENT_TEMPLATE_DIR / f"{preferred_stem}.md"
    if not preferred_path.exists():
        return preferred_path
    try:
        existing_preferred_template = _load_seeded_agent_template(preferred_path)
    except ValueError:
        existing_preferred_template = None
    if existing_preferred_template and existing_preferred_template.agent_id == agent.agent_id:
        return preferred_path
    fallback_stem = _seeded_agent_file_stem(agent.agent_id)
    fallback_path = _SEEDED_AGENT_TEMPLATE_DIR / f"{preferred_stem}_{fallback_stem}.md"
    if not fallback_path.exists():
        return fallback_path
    return _SEEDED_AGENT_TEMPLATE_DIR / (
        f"{preferred_stem}_{fallback_stem}_{uuid.uuid4().hex[:8]}.md"
    )


def apply_seeded_agent_template_to_agent(
    agent: AgentDefinition,
    template: SeededAgentTemplate,
) -> bool:
    changed = False
    desired_meta = dict(template.meta)
    comparisons = {
        "name": template.name,
        "slug": template.slug,
        "description": template.description,
        "prompt": template.prompt.rstrip() + "\n" if template.prompt else "",
        "runtime_kind": AgentRuntimeKind(template.runtime_kind),
        "request_model_key": template.request_model_key,
        "message_name": template.message_name,
        "structured_response_key": template.structured_response_key,
        "structured_response_source_key": template.structured_response_source_key,
        "structured_response_default": template.structured_response_default,
        "allow_background_run": template.allow_background_run,
        "show_in_supervisor": template.show_in_supervisor,
        "is_active": template.is_active,
        "is_public": template.is_public,
        "created_by": "system",
        "meta": desired_meta,
    }
    for field_name, field_value in comparisons.items():
        if getattr(agent, field_name) != field_value:
            setattr(agent, field_name, field_value)
            changed = True
    return changed


def _assignment_rows_for_agent(db: Session, agent_id: str) -> list[AgentToolAssignment]:
    return (
        db.query(AgentToolAssignment)
        .filter(AgentToolAssignment.agent_id == agent_id)
        .all()
    )


def _tool_lookup(db: Session) -> dict[str, ToolCatalog]:
    return {
        row.tool_id: row
        for row in db.query(ToolCatalog).all()
    }


def reconcile_seeded_agent_tool_assignments(
    db: Session,
    *,
    agent_id: str,
    template: SeededAgentTemplate,
) -> bool:
    current_rows = {
        row.tool_id: row
        for row in _assignment_rows_for_agent(db, agent_id)
    }
    tool_lookup = _tool_lookup(db)
    desired_tool_ids = {
        tool_id
        for tool_id in template.tool_ids
        if tool_id in tool_lookup and tool_lookup[tool_id].is_active
    }
    changed = False
    for tool_id, row in list(current_rows.items()):
        if tool_id not in desired_tool_ids:
            db.delete(row)
            changed = True
    for tool_id in sorted(desired_tool_ids):
        if tool_id in current_rows:
            continue
        db.add(
            AgentToolAssignment(
                agent_id=agent_id,
                tool_id=tool_id,
                meta={"seeded": True},
            )
        )
        changed = True
    if changed:
        db.flush()
    return changed


def sync_seeded_agent_source_from_db(db: Session, agent: AgentDefinition) -> bool:
    tool_rows = _assignment_rows_for_agent(db, agent.agent_id)
    tool_lookup = _tool_lookup(db)
    file_path = _resolve_seeded_agent_file_path(agent)
    template = build_seeded_agent_template_from_db(
        agent=agent,
        tool_rows=tool_rows,
        tool_lookup=tool_lookup,
        file_path=file_path,
    )
    write_seeded_agent_template(template)
    agent.meta = dict(template.meta)
    return True


def _code_tool_specs() -> list[_CodeToolSpec]:
    from tools.research import TOOL_NAMES
    judge_tools = ['judge_read_case','judge_read_source','judge_grep_source','judge_submit']
    return [_CodeToolSpec(n, n, "Evaluator-only tool: " + n, "local") for n in judge_tools] + [_CodeToolSpec(n, n, "Run-scoped research tool: " + n, "local") for n in TOOL_NAMES] + [
        _CodeToolSpec("ask_user_input", "ask_user_input", "Ask the user for a specific input value.", "local"),
        _CodeToolSpec("ask_user_input_spreadsheet", "ask_user_input_spreadsheet", "Collect tabular spreadsheet-style user input.", "local"),
        _CodeToolSpec("manage_conversation_plan", "manage_conversation_plan", "Create or update a conversation execution plan.", "local"),
        _CodeToolSpec("read_skill", "read_skill", "Read the full content of a configured skill by skill_id.", "local"),
        _CodeToolSpec("describe_file", "describe_file", "Inspect a file and summarize its contents.", "local"),
        _CodeToolSpec("python_repl", "python_repl", "Run Python code to inspect or transform data.", "local"),
        _CodeToolSpec("bash_tool", "bash_tool", "Run shell commands subject to policy checks.", "local"),
        _CodeToolSpec("upload_file", "upload_file", "Upload a file for agent use.", "local"),
        _CodeToolSpec("download_file", "download_file", "Download a file from a URL.", "local"),
        _CodeToolSpec("web_search", "web_search", "Search the web for current information.", "local"),
        _CodeToolSpec("describe_image", "describe_image", "Describe an image asset or screenshot.", "local"),
        _CodeToolSpec("run_memory_extraction_job", "run_memory_extraction_job", "Persist durable memory facts from a completed trace.", "local"),
        _CodeToolSpec("notify_user", "notify_user", "Post a notification (message, insight, alert, digest) to the user's Inbox.", "local"),
    ]


def _local_tool_resolver_map() -> dict[str, Callable[[], Any]]:
    from tools.research import TOOL_NAMES
    return {
        **{n: (lambda name=n: getattr(__import__('tools.evaluation_judge', fromlist=[name]), name)) for n in ['judge_read_case','judge_read_source','judge_grep_source','judge_submit']},
        **{n: (lambda name=n: getattr(__import__("tools.research", fromlist=[name]), name)) for n in TOOL_NAMES},
        "ask_user_input": lambda: __import__("tools.ui_components", fromlist=["ask_user_input"]).ask_user_input,
        "ask_user_input_spreadsheet": lambda: __import__("tools.misc", fromlist=["ask_user_input_spreadsheet"]).ask_user_input_spreadsheet,
        "manage_conversation_plan": lambda: __import__("tools.conversation_plan", fromlist=["manage_conversation_plan"]).manage_conversation_plan,
        "read_skill": lambda: __import__("agents.sub_agents", fromlist=["read_skill"]).read_skill,
        "describe_file": lambda: __import__("tools.misc", fromlist=["describe_file"]).describe_file,
        "python_repl": lambda: __import__("tools.misc", fromlist=["python_repl"]).python_repl,
        "bash_tool": lambda: __import__("agents.bash_tool", fromlist=["bash_tool"]).bash_tool,
        "upload_file": lambda: __import__("tools.misc", fromlist=["upload_file"]).upload_file,
        "download_file": lambda: __import__("tools.misc", fromlist=["download_file"]).download_file,
        "web_search": lambda: __import__("tools.misc", fromlist=["web_search"]).web_search,
        "describe_image": lambda: __import__("tools.misc", fromlist=["describe_image"]).describe_image,
        "run_memory_extraction_job": lambda: __import__("agents.sub_agents", fromlist=["run_memory_extraction_job"]).run_memory_extraction_job,
        "notify_user": lambda: __import__("tools.notify_tools", fromlist=["notify_user"]).notify_user,
    }




def _stringify_annotation(annotation: Any) -> str | None:
    if annotation in (None, inspect.Signature.empty, Any):
        return None
    name = getattr(annotation, "__name__", None)
    if name:
        return name
    text = repr(annotation).replace("typing.", "")
    return text if text != "None" else None


def _annotation_to_json_schema(annotation: Any) -> dict[str, Any] | None:
    if annotation in (inspect.Signature.empty, Any):
        return None
    if annotation in (None, type(None)):
        return {"type": "null"}

    origin = get_origin(annotation)
    if origin is Literal:
        values = list(get_args(annotation))
        schema: dict[str, Any] = {"enum": values}
        value_types = {type(value) for value in values if value is not None}
        if len(value_types) == 1:
            value_type = next(iter(value_types))
            type_schema = _annotation_to_json_schema(value_type)
            if type_schema and isinstance(type_schema.get("type"), str):
                schema["type"] = type_schema["type"]
        return schema

    if origin in (list, tuple, set, frozenset):
        item_args = get_args(annotation)
        item_schema = _annotation_to_json_schema(item_args[0]) if item_args else None
        schema = {"type": "array"}
        if item_schema is not None:
            schema["items"] = item_schema
        return schema

    if origin is dict:
        dict_args = get_args(annotation)
        value_schema = _annotation_to_json_schema(dict_args[1]) if len(dict_args) == 2 else None
        schema = {"type": "object"}
        if value_schema is not None:
            schema["additionalProperties"] = value_schema
        return schema

    if origin is not None and "Union" in repr(origin):
        member_schemas = [
            schema
            for schema in (_annotation_to_json_schema(arg) for arg in get_args(annotation))
            if schema is not None
        ]
        if not member_schemas:
            return None
        return member_schemas[0] if len(member_schemas) == 1 else {"anyOf": member_schemas}

    if isinstance(annotation, type):
        primitive_schema = {
            str: {"type": "string"},
            int: {"type": "integer"},
            float: {"type": "number"},
            bool: {"type": "boolean"},
            list: {"type": "array"},
            tuple: {"type": "array"},
            set: {"type": "array"},
            frozenset: {"type": "array"},
            dict: {"type": "object"},
        }.get(annotation)
        if primitive_schema is not None:
            return primitive_schema

        model_json_schema = getattr(annotation, "model_json_schema", None)
        if callable(model_json_schema):
            return model_json_schema()

    return None


def _json_safe_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        json.dumps(value)
        return value
    except TypeError:
        return json.loads(json.dumps(value, default=str))


def _build_local_tool_contract(tool_id: str) -> dict[str, Any]:
    with _tool_contract_cache_lock:
        cached = _tool_contract_cache.get(tool_id)
    if cached is not None:
        return dict(cached)

    contract: dict[str, Any] = {}
    resolver = _local_tool_resolver_map().get(tool_id)
    if resolver is None:
        return contract

    try:
        tool = resolver()
        input_source: str | None = None
        output_source: str | None = None
        args = getattr(tool, "args", None)

        args_schema = getattr(tool, "tool_call_schema", None) or getattr(tool, "args_schema", None)
        if args_schema is not None and callable(getattr(args_schema, "model_json_schema", None)):
            try:
                contract["input_schema"] = _json_safe_value(
                    args_schema.model_json_schema()
                )
                input_source = "args_schema"
            except PydanticInvalidForJsonSchema:
                logger.info(
                    "Skipping JSON schema export for tool_id=%s because its "
                    "args_schema contains unsupported callable fields",
                    tool_id,
                )

        if not input_source:
            if isinstance(args, dict) and args:
                contract["input_schema"] = _json_safe_value(
                    {"type": "object", "properties": args}
                )
                input_source = "tool_args"

        call_target = getattr(tool, "func", None) or getattr(tool, "coroutine", None)
        if callable(call_target):
            try:
                return_annotation = inspect.get_annotations(
                    call_target,
                    eval_str=True,
                ).get("return", inspect.signature(call_target).return_annotation)
            except (TypeError, ValueError):
                return_annotation = inspect.Signature.empty
            output_schema = _annotation_to_json_schema(return_annotation)
            if output_schema is not None:
                contract["output_schema"] = _json_safe_value(output_schema)
                output_source = "return_annotation"
            else:
                output_type = _stringify_annotation(return_annotation)
                if output_type:
                    contract["output_type"] = output_type
                    output_source = "return_annotation"

        if input_source or output_source:
            contract["schema_source"] = "+".join(
                part for part in (input_source, output_source) if part
            )
    except Exception:
        logger.exception("Failed to inspect local tool contract for tool_id=%s", tool_id)

    with _tool_contract_cache_lock:
        _tool_contract_cache[tool_id] = dict(contract)
    return dict(contract)


def _build_tool_catalog_meta(spec: _CodeToolSpec) -> dict[str, Any]:
    meta = dict(spec.meta or {})
    if spec.tool_type == ToolCatalogType.LOCAL.value:
        meta.update(_build_local_tool_contract(spec.tool_id))
        return meta

    if spec.tool_type == ToolCatalogType.MCP.value and spec.source_key:
        meta.setdefault("catalog_scope", "mcp_server")
        meta.setdefault(
            "catalog_note",
            "This entry enables a remote MCP source. Individual remote tool schemas are not loaded into the admin catalog.",
        )
    return meta


def _create_tool_catalog_row(
    db: Session,
    *,
    spec: _CodeToolSpec,
    desired_meta: dict[str, Any],
    desired_type: ToolCatalogType,
) -> tuple[ToolCatalog, bool]:
    created = ToolCatalog(
        tool_id=spec.tool_id,
        name=spec.name,
        description=spec.description,
        tool_type=desired_type,
        source_key=spec.source_key,
        is_active=spec.is_active,
        meta=desired_meta,
    )
    begin_nested = getattr(db, "begin_nested", None)
    try:
        if callable(begin_nested):
            with begin_nested():
                db.add(created)
                db.flush()
        else:
            db.add(created)
            db.flush()
        return created, True
    except IntegrityError:
        existing = (
            db.query(ToolCatalog)
            .filter(ToolCatalog.tool_id == spec.tool_id)
            .first()
        )
        if existing is None:
            raise
        return existing, False


def sync_code_tool_catalog(db: Session) -> dict[str, int]:
    existing = {
        row.tool_id: row
        for row in db.query(ToolCatalog).all()
    }
    created = 0
    updated = 0
    desired_ids = {spec.tool_id for spec in _code_tool_specs()}
    for spec in _code_tool_specs():
        row = existing.get(spec.tool_id)
        desired_meta = _build_tool_catalog_meta(spec)
        desired_type = ToolCatalogType(spec.tool_type)
        if row is None:
            row, was_created = _create_tool_catalog_row(
                db,
                spec=spec,
                desired_meta=desired_meta,
                desired_type=desired_type,
            )
            existing[spec.tool_id] = row
            if was_created:
                created += 1
                continue
        changed = False
        for field_name, field_value in {
            "name": spec.name,
            "description": spec.description,
            "tool_type": desired_type,
            "source_key": spec.source_key,
            "is_active": spec.is_active,
            "meta": desired_meta,
        }.items():
            if getattr(row, field_name) != field_value:
                setattr(row, field_name, field_value)
                changed = True
        if changed:
            updated += 1
    for tool_id, row in existing.items():
        if tool_id in desired_ids:
            continue
        if row.is_active:
            row.is_active = False
            updated += 1
    if created or updated:
        db.flush()
    return {"created": created, "updated": updated}


def _tool_catalog_row_to_definition(row: ToolCatalog) -> ToolCatalogDefinition:
    meta = dict(row.meta or {})
    return ToolCatalogDefinition(
        tool_id=row.tool_id,
        name=row.name,
        description=row.description or "",
        tool_type=row.tool_type.value,
        source_key=row.source_key,
        is_active=row.is_active,
        meta=meta,
        input_schema=meta.get("input_schema"),
        output_schema=meta.get("output_schema"),
        output_type=_normalize_string(meta.get("output_type")) or None,
        schema_source=_normalize_string(meta.get("schema_source")) or None,
    )


def _cache_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _latest_cache_timestamp(rows: list[Any]) -> str | None:
    timestamps = [
        timestamp
        for timestamp in (_cache_timestamp(row.updated_at) for row in rows)
        if timestamp is not None
    ]
    return max(timestamps, default=None)


def _cache_state_from_rows(
    *,
    agents: list[AgentDefinition],
    tool_catalog: list[ToolCatalog],
    assignments: list[AgentToolAssignment],
) -> AgentCacheState:
    return AgentCacheState(
        agent_count=len(agents),
        tool_catalog_count=len(tool_catalog),
        assignment_count=len(assignments),
        latest_agent_update=_latest_cache_timestamp(agents),
        latest_tool_catalog_update=_latest_cache_timestamp(tool_catalog),
        latest_assignment_update=_latest_cache_timestamp(assignments),
    )


def _load_agent_cache_state(db: Session) -> AgentCacheState:
    agents = db.query(AgentDefinition).all()
    tool_catalog = db.query(ToolCatalog).all()
    assignments = db.query(AgentToolAssignment).all()
    return _cache_state_from_rows(
        agents=agents,
        tool_catalog=tool_catalog,
        assignments=assignments,
    )


def _load_agent_snapshot(db: Session) -> AgentCacheSnapshot:
    agents = db.query(AgentDefinition).filter(AgentDefinition.is_active.is_(True)).all()
    tool_catalog = db.query(ToolCatalog).filter(ToolCatalog.is_active.is_(True)).all()
    tool_by_id = {row.tool_id: row for row in tool_catalog}
    tool_assignments = db.query(AgentToolAssignment).all()
    tool_ids_by_agent: dict[str, list[str]] = {}
    for row in tool_assignments:
        if row.tool_id not in tool_by_id:
            continue
        tool_ids_by_agent.setdefault(row.agent_id, []).append(row.tool_id)
    definitions = tuple(
        AgentRuntimeDefinition(
            agent_id=row.agent_id,
            name=row.name,
            slug=row.slug,
            description=row.description,
            prompt=row.prompt,
            runtime_kind=row.runtime_kind.value,
            request_model_key=row.request_model_key,
            message_name=row.message_name,
            structured_response_key=row.structured_response_key,
            structured_response_source_key=row.structured_response_source_key,
            structured_response_default=row.structured_response_default,
            allow_background_run=row.allow_background_run,
            show_in_supervisor=row.show_in_supervisor,
            is_active=row.is_active,
            is_public=row.is_public,
            tool_ids=tuple(sorted(tool_ids_by_agent.get(row.agent_id, []))),
            updated_at=row.updated_at,
            meta=dict(row.meta or {}),
        )
        for row in sorted(agents, key=lambda item: item.name.lower())
    )
    tools_by_agent = {
        definition.agent_id: tuple(
            _tool_catalog_row_to_definition(tool_by_id[tool_id])
            for tool_id in definition.tool_ids
            if tool_id in tool_by_id
        )
        for definition in definitions
    }
    return AgentCacheSnapshot(
        agents=definitions,
        by_id={definition.agent_id: definition for definition in definitions},
        tools_by_agent=tools_by_agent,
        tool_catalog=tuple(
            _tool_catalog_row_to_definition(row)
            for row in sorted(tool_catalog, key=lambda item: (item.tool_type.value, item.name.lower()))
        ),
    )


def mark_agent_definition_cache_dirty(
    db: Session,
    *,
    agent: AgentDefinition | None = None,
) -> None:
    # Touching the agent row gives all workers a shared invalidation signal.
    if agent is not None:
        agent.updated_at = datetime.now()
    db.flush()


def refresh_agent_definition_cache(db: Session | None = None) -> AgentCacheSnapshot:
    owns_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        snapshot = _load_agent_snapshot(db)
        cache_state = _load_agent_cache_state(db)
    finally:
        if owns_session:
            db.close()
    with _agent_cache_lock:
        global _agent_cache, _agent_cache_state
        _agent_cache = snapshot
        _agent_cache_state = cache_state
    return snapshot


def initialize_agent_definition_cache() -> AgentCacheSnapshot:
    try:
        return refresh_agent_definition_cache()
    except ProgrammingError:
        logger.warning("Agent cache initialization skipped because tables are missing")
        return _EMPTY_CACHE


def _ensure_agent_definition_cache(db: Session | None = None) -> AgentCacheSnapshot:
    owns_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        cache_state = _load_agent_cache_state(db)
        with _agent_cache_lock:
            snapshot = _agent_cache
            cached_state = _agent_cache_state
        if not snapshot.by_id or cached_state != cache_state:
            return refresh_agent_definition_cache(db)
        return snapshot
    except ProgrammingError:
        logger.warning("Agent cache refresh skipped because tables are missing")
        return _EMPTY_CACHE
    finally:
        if owns_session:
            db.close()


def get_agent_runtime_definition(agent_id: str) -> AgentRuntimeDefinition | None:
    snapshot = _ensure_agent_definition_cache()
    return snapshot.by_id.get(agent_id)


def list_agent_runtime_definitions() -> list[AgentRuntimeDefinition]:
    snapshot = _ensure_agent_definition_cache()
    return list(snapshot.agents)


def get_cached_tool_catalog() -> list[ToolCatalogDefinition]:
    snapshot = _ensure_agent_definition_cache()
    return list(snapshot.tool_catalog)


def get_agent_tool_catalog_entries(agent_id: str) -> list[ToolCatalogDefinition]:
    snapshot = _ensure_agent_definition_cache()
    return list(snapshot.tools_by_agent.get(agent_id, ()))


def get_agent_local_tools(agent_id: str) -> list[Any]:
    resolver_map = _local_tool_resolver_map()
    tools: list[Any] = []
    for row in get_agent_tool_catalog_entries(agent_id):
        if row.tool_type != ToolCatalogType.LOCAL.value:
            continue
        resolver = resolver_map.get(row.tool_id)
        if resolver is None:
            logger.warning("No local tool resolver registered for tool_id=%s", row.tool_id)
            continue
        tools.append(resolver())
    return tools




def _find_existing_seeded_agent(
    db: Session,
    template: SeededAgentTemplate,
) -> AgentDefinition | None:
    return (
        db.query(AgentDefinition)
        .filter(
            (AgentDefinition.agent_id == template.agent_id)
            | (AgentDefinition.slug == template.slug)
        )
        .first()
    )


def _create_seeded_agent(
    db: Session,
    template: SeededAgentTemplate,
) -> tuple[AgentDefinition, bool]:
    created = AgentDefinition(
        agent_id=template.agent_id,
        name=template.name,
        slug=template.slug,
        description=template.description,
        prompt=template.prompt,
        runtime_kind=AgentRuntimeKind(template.runtime_kind),
        request_model_key=template.request_model_key,
        message_name=template.message_name,
        structured_response_key=template.structured_response_key,
        structured_response_source_key=template.structured_response_source_key,
        structured_response_default=template.structured_response_default,
        allow_background_run=template.allow_background_run,
        show_in_supervisor=template.show_in_supervisor,
        created_by="system",
        is_active=template.is_active,
        is_public=template.is_public,
        meta=template.meta,
    )
    begin_nested = getattr(db, "begin_nested", None)
    try:
        if callable(begin_nested):
            with begin_nested():
                db.add(created)
                db.flush()
        else:
            db.add(created)
            db.flush()
        return created, True
    except IntegrityError:
        existing = _find_existing_seeded_agent(db, template)
        if existing is None:
            raise
        return existing, False


def deactivate_archived_default_agents(db: Session) -> int:
    """Retire inherited global defaults without altering user-created agents."""
    retired_ids = {
        'browser_agent', 'memory_extraction_agent', 'ml_researcher',
        'rfq_cost_analyst', 'rfq_process_analyst', 'rfq_product_analyst',
        'rfq_requirements_analyst', 'wiki_maintainer_agent',
    }
    changed = 0
    for agent in db.query(AgentDefinition).filter(
        AgentDefinition.agent_id.in_(retired_ids),
        AgentDefinition.created_by == 'system',
    ).all():
        if not (agent.meta or {}).get('seeded'):
            continue
        if agent.is_active or agent.show_in_supervisor:
            agent.is_active = False
            agent.show_in_supervisor = False
            changed += 1
    return changed


def ensure_seeded_agents(db: Session | None = None) -> dict[str, int]:
    owns_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        tool_sync = sync_code_tool_catalog(db)
        created_count = 0
        updated_count = deactivate_archived_default_agents(db)
        assignment_count = 0
        for template in load_seeded_agents():
            existing = _find_existing_seeded_agent(db, template)
            created = False
            if existing is None:
                existing, created = _create_seeded_agent(db, template)
                if created:
                    created_count += 1
            if not created and apply_seeded_agent_template_to_agent(existing, template):
                updated_count += 1
            if reconcile_seeded_agent_tool_assignments(
                db,
                agent_id=existing.agent_id,
                template=template,
            ):
                assignment_count += 1
        if created_count or updated_count or assignment_count or tool_sync["created"] or tool_sync["updated"]:
            db.commit()
        refresh_agent_definition_cache(db)
        return {
            "created": created_count,
            "updated": updated_count,
            "assignment_updates": assignment_count,
            "tool_catalog_created": tool_sync["created"],
            "tool_catalog_updated": tool_sync["updated"],
        }
    except (SQLAlchemyError, ValueError):
        if owns_session:
            db.rollback()
        raise
    finally:
        if owns_session:
            db.close()


def render_agent_prompt(agent_id: str, prompt_template: str) -> str:
    from agents.registry import (
        build_supervisor_agent_descriptions_section,
        build_supervisor_delegate_prompt_section,
    )
    rendered = prompt_template
    if "{registered_agents_delegate_section}" in rendered or "{registered_agents_description_section}" in rendered:
        rendered = rendered.format(
            registered_agents_delegate_section=build_supervisor_delegate_prompt_section(),
            registered_agents_description_section=build_supervisor_agent_descriptions_section(),
        )
    return rendered
