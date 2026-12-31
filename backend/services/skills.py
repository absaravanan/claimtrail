from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import tomllib
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy.exc import ProgrammingError, SQLAlchemyError
from sqlalchemy.orm import Session

from cruds.db import (
    SessionLocal,
    Skill,
    SkillAgentAssignment,
    SkillAssignmentType,
    SkillScopeType,
)
from endpoints.schemas import SkillDefinition, SkillScope
from services.knowledge_mirror import (
    build_knowledge_search_prompt_section,
    delete_skill_from_mirror,
    sync_skill_to_mirror,
)

logger = logging.getLogger(__name__)

_SEEDED_SKILL_TEMPLATE_DIR = (
    Path(__file__).resolve().parents[1] / "seed_data" / "skills"
)
_SEEDED_SKILL_FRONTMATTER_DELIMITER = "+++"
_SEEDED_ASSIGNMENT_META = {"seeded": True}
_SEEDED_META_TRANSIENT_KEYS = {"seed_file"}


@dataclass(frozen=True)
class SeededSkillTemplate:
    file_path: Path
    skill_id: str
    name: str
    slug: str
    summary: str
    content: str
    scope_type: SkillScope
    workspace_id: str | None
    user_id: str | None
    is_public: bool
    is_active: bool
    allowed_agent_ids: tuple[str, ...]
    default_agent_ids: tuple[str, ...]
    meta: dict[str, Any]


def _normalize_string_list(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        item_value = str(item).strip()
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


def _split_seeded_skill_document(document: str) -> tuple[dict[str, Any], str]:
    prefix = f"{_SEEDED_SKILL_FRONTMATTER_DELIMITER}\n"
    if not document.startswith(prefix):
        raise ValueError(
            "Seeded skill files must start with TOML frontmatter delimited by +++"
        )
    end_marker = f"\n{_SEEDED_SKILL_FRONTMATTER_DELIMITER}\n"
    end_index = document.find(end_marker, len(prefix))
    if end_index == -1:
        raise ValueError("Seeded skill frontmatter is missing the closing delimiter")

    frontmatter_text = document[len(prefix):end_index]
    body = document[end_index + len(end_marker):].lstrip("\n")
    frontmatter = tomllib.loads(frontmatter_text)
    if not isinstance(frontmatter, dict):
        raise ValueError("Seeded skill frontmatter must parse into a table")
    return frontmatter, body


def _load_seeded_skill_template(path: Path) -> SeededSkillTemplate:
    frontmatter, content = _split_seeded_skill_document(path.read_text(encoding="utf-8"))
    skill_id = str(frontmatter["skill_id"]).strip()
    name = str(frontmatter["name"]).strip()
    slug = slugify_skill_name(str(frontmatter.get("slug", name)))
    summary = str(frontmatter.get("summary", "")).strip()
    scope_type = SkillScope(str(frontmatter.get("scope_type", SkillScope.GLOBAL.value)))
    workspace_id = (
        str(frontmatter["workspace_id"]).strip()
        if frontmatter.get("workspace_id") is not None
        else None
    )
    if workspace_id == "":
        workspace_id = None
    user_id = (
        str(frontmatter["user_id"]).strip()
        if frontmatter.get("user_id") is not None
        else None
    )
    if user_id == "":
        user_id = None
    allowed_agent_ids = _normalize_string_list(frontmatter.get("allowed_agent_ids", []))
    default_agent_ids = _normalize_string_list(frontmatter.get("default_agent_ids", []))
    meta = _normalize_seeded_meta(frontmatter.get("meta"), file_name=path.name)
    return SeededSkillTemplate(
        file_path=path,
        skill_id=skill_id,
        name=name,
        slug=slug,
        summary=summary,
        content=content.rstrip() + "\n" if content else "",
        scope_type=scope_type,
        workspace_id=workspace_id,
        user_id=user_id,
        is_public=bool(frontmatter.get("is_public", False)),
        is_active=bool(frontmatter.get("is_active", True)),
        allowed_agent_ids=allowed_agent_ids,
        default_agent_ids=default_agent_ids,
        meta=meta,
    )


def load_seeded_skill_templates() -> list[SeededSkillTemplate]:
    if not _SEEDED_SKILL_TEMPLATE_DIR.exists():
        return []
    templates: list[SeededSkillTemplate] = []
    for path in sorted(_SEEDED_SKILL_TEMPLATE_DIR.glob("*.md")):
        try:
            templates.append(_load_seeded_skill_template(path))
        except ValueError as exc:
            logger.warning(
                "Skipping malformed seeded skill file %s: %s",
                path.name,
                exc,
            )
    return templates


def get_seeded_skill_template(skill_id: str) -> SeededSkillTemplate | None:
    for template in load_seeded_skill_templates():
        if template.skill_id == skill_id:
            return template
    return None


def _toml_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_literal(item) for item in value) + "]"
    raise TypeError(f"Unsupported TOML literal type: {type(value)!r}")


def _serialize_seeded_skill_template(template: SeededSkillTemplate) -> str:
    lines = [
        _SEEDED_SKILL_FRONTMATTER_DELIMITER,
        f"skill_id = {_toml_literal(template.skill_id)}",
        f"name = {_toml_literal(template.name)}",
        f"slug = {_toml_literal(template.slug)}",
        f"summary = {_toml_literal(template.summary)}",
        f"scope_type = {_toml_literal(template.scope_type.value)}",
        f"workspace_id = {_toml_literal(template.workspace_id)}"
        if template.workspace_id is not None
        else "workspace_id = \"\"",
        f"user_id = {_toml_literal(template.user_id)}"
        if template.user_id is not None
        else "user_id = \"\"",
        f"is_public = {_toml_literal(template.is_public)}",
        f"is_active = {_toml_literal(template.is_active)}",
        f"allowed_agent_ids = {_toml_literal(list(template.allowed_agent_ids))}",
        f"default_agent_ids = {_toml_literal(list(template.default_agent_ids))}",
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
            _SEEDED_SKILL_FRONTMATTER_DELIMITER,
            "",
            template.content.rstrip(),
            "",
        ]
    )
    return "\n".join(lines)


def write_seeded_skill_template(template: SeededSkillTemplate) -> None:
    template.file_path.parent.mkdir(parents=True, exist_ok=True)
    template.file_path.write_text(
        _serialize_seeded_skill_template(template),
        encoding="utf-8",
    )


def build_seeded_skill_template_from_db(
    *,
    skill: Skill,
    assignments: list[SkillAgentAssignment],
    file_path: Path,
) -> SeededSkillTemplate:
    allow_agent_ids = sorted(
        row.agent_id
        for row in assignments
        if row.assignment_type == SkillAssignmentType.ALLOW
    )
    default_agent_ids = sorted(
        row.agent_id
        for row in assignments
        if row.assignment_type == SkillAssignmentType.DEFAULT_LOAD
    )
    return SeededSkillTemplate(
        file_path=file_path,
        skill_id=skill.skill_id,
        name=skill.name,
        slug=skill.slug,
        summary=skill.summary,
        content=skill.content.rstrip() + "\n" if skill.content else "",
        scope_type=SkillScope(skill.scope_type.value),
        workspace_id=skill.workspace_id,
        user_id=skill.user_id,
        is_public=False if skill.is_public is None else skill.is_public,
        is_active=True if skill.is_active is None else skill.is_active,
        allowed_agent_ids=tuple(allow_agent_ids),
        default_agent_ids=tuple(default_agent_ids),
        meta=_normalize_seeded_meta(skill.meta, file_name=file_path.name),
    )


def _seeded_skill_file_stem(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return normalized or f"skill_{uuid.uuid4().hex[:8]}"


def _resolve_seeded_skill_file_path(skill: Skill) -> Path:
    existing_template = get_seeded_skill_template(skill.skill_id)
    if existing_template is not None:
        return existing_template.file_path

    existing_seed_file = (skill.meta or {}).get("seed_file")
    if isinstance(existing_seed_file, str) and existing_seed_file.strip():
        file_name = Path(existing_seed_file).name
        if file_name:
            return _SEEDED_SKILL_TEMPLATE_DIR / file_name

    preferred_stem = _seeded_skill_file_stem(skill.slug or skill.name or skill.skill_id)
    preferred_path = _SEEDED_SKILL_TEMPLATE_DIR / f"{preferred_stem}.md"
    if not preferred_path.exists():
        return preferred_path

    try:
        existing_preferred_template = _load_seeded_skill_template(preferred_path)
    except ValueError:
        existing_preferred_template = None
    if (
        existing_preferred_template is not None
        and existing_preferred_template.skill_id == skill.skill_id
    ):
        return preferred_path

    fallback_stem = _seeded_skill_file_stem(skill.skill_id)
    fallback_path = _SEEDED_SKILL_TEMPLATE_DIR / f"{preferred_stem}_{fallback_stem}.md"
    if not fallback_path.exists():
        return fallback_path

    return _SEEDED_SKILL_TEMPLATE_DIR / (
        f"{preferred_stem}_{fallback_stem}_{uuid.uuid4().hex[:8]}.md"
    )


def apply_seeded_skill_template_to_skill(skill: Skill, template: SeededSkillTemplate) -> bool:
    changed = False
    desired_scope_type = SkillScopeType(template.scope_type.value)
    desired_meta = dict(template.meta)
    desired_content = template.content.rstrip() + "\n" if template.content else ""

    comparisons = {
        "name": template.name,
        "slug": template.slug,
        "summary": template.summary,
        "content": desired_content,
        "scope_type": desired_scope_type,
        "workspace_id": template.workspace_id,
        "user_id": template.user_id,
        "created_by": "system",
        "is_active": template.is_active,
        "is_public": template.is_public,
        "meta": desired_meta,
    }
    for field_name, field_value in comparisons.items():
        if getattr(skill, field_name) != field_value:
            setattr(skill, field_name, field_value)
            changed = True
    return changed


def _assignment_rows_for_skill(db: Session, skill_id: str) -> list[SkillAgentAssignment]:
    return (
        db.query(SkillAgentAssignment)
        .filter(SkillAgentAssignment.skill_id == skill_id)
        .all()
    )


def sync_seeded_skill_source_from_db(db: Session, skill: Skill) -> bool:
    assignments = _assignment_rows_for_skill(db, skill.skill_id)
    file_path = _resolve_seeded_skill_file_path(skill)
    template = build_seeded_skill_template_from_db(
        skill=skill,
        assignments=assignments,
        file_path=file_path,
    )
    write_seeded_skill_template(template)
    skill.meta = dict(template.meta)
    return True


def reconcile_seeded_skill_assignments(
    db: Session,
    *,
    skill_id: str,
    template: SeededSkillTemplate,
) -> bool:
    rows = _assignment_rows_for_skill(db, skill_id)
    current_rows = {
        (row.agent_id, row.assignment_type): row
        for row in rows
    }
    desired_rows = {
        (agent_id, SkillAssignmentType.ALLOW)
        for agent_id in template.allowed_agent_ids
    } | {
        (agent_id, SkillAssignmentType.DEFAULT_LOAD)
        for agent_id in template.default_agent_ids
    }

    changed = False
    for key, row in list(current_rows.items()):
        if key not in desired_rows:
            db.delete(row)
            changed = True
            continue
        if row.meta != _SEEDED_ASSIGNMENT_META:
            row.meta = dict(_SEEDED_ASSIGNMENT_META)
            changed = True

    for agent_id, assignment_type in sorted(
        desired_rows,
        key=lambda row: (row[0], row[1].value),
    ):
        if (agent_id, assignment_type) in current_rows:
            continue
        db.add(
            SkillAgentAssignment(
                skill_id=skill_id,
                agent_id=agent_id,
                assignment_type=assignment_type,
                meta=dict(_SEEDED_ASSIGNMENT_META),
            )
        )
        changed = True

    if changed:
        db.flush()
    return changed


def slugify_skill_name(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return normalized or f"skill-{uuid.uuid4().hex[:8]}"


def skill_content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SkillCacheSnapshot:
    definitions: tuple[SkillDefinition, ...]
    default_assignments: dict[str, tuple[str, ...]]


_EMPTY_CACHE = SkillCacheSnapshot(definitions=(), default_assignments={})
_skill_cache = _EMPTY_CACHE
_skill_cache_lock = threading.Lock()


def _to_scope(scope_type: SkillScopeType) -> SkillScope:
    return SkillScope(scope_type.value)


def _load_skill_snapshot(db: Session) -> SkillCacheSnapshot:
    skills = db.query(Skill).filter(Skill.is_active.is_(True)).all()
    assignments = db.query(SkillAgentAssignment).all()

    assignment_map: dict[str, dict[str, set[str]]] = {}
    default_assignments: dict[str, set[str]] = {}
    for row in assignments:
        skill_assignments = assignment_map.setdefault(
            row.skill_id, {"allow": set(), "default_load": set()}
        )
        skill_assignments[row.assignment_type.value].add(row.agent_id)
        if row.assignment_type == SkillAssignmentType.DEFAULT_LOAD:
            default_assignments.setdefault(row.agent_id, set()).add(row.skill_id)

    definitions = []
    for skill in skills:
        per_skill = assignment_map.get(skill.skill_id, {})
        definitions.append(
            SkillDefinition(
                skill_id=skill.skill_id,
                name=skill.name,
                slug=skill.slug,
                summary=skill.summary,
                scope_type=_to_scope(skill.scope_type),
                workspace_id=skill.workspace_id,
                user_id=skill.user_id,
                allowed_agent_ids=sorted(per_skill.get("allow", set())),
                default_agent_ids=sorted(per_skill.get("default_load", set())),
                updated_at=skill.updated_at,
                meta={
                    **(skill.meta or {}),
                    "content_hash": skill_content_hash(skill.content),
                    "is_public": skill.is_public,
                },
            )
        )

    return SkillCacheSnapshot(
        definitions=tuple(definitions),
        default_assignments={
            agent_id: tuple(sorted(skill_ids))
            for agent_id, skill_ids in default_assignments.items()
        },
    )


def refresh_skill_definition_cache(db: Session | None = None) -> SkillCacheSnapshot:
    own_session = False
    if db is None:
        db = SessionLocal()
        own_session = True

    try:
        snapshot = _load_skill_snapshot(db)
    except (ProgrammingError, SQLAlchemyError) as exc:
        logger.warning("Skill cache refresh skipped: %s", exc)
        snapshot = _EMPTY_CACHE
    finally:
        if own_session:
            db.close()

    with _skill_cache_lock:
        global _skill_cache
        _skill_cache = snapshot
    return snapshot


def initialize_skill_definition_cache() -> SkillCacheSnapshot:
    return refresh_skill_definition_cache()


def get_skill_definition_cache() -> SkillCacheSnapshot:
    with _skill_cache_lock:
        return _skill_cache


def _matches_scope(
    definition: SkillDefinition, workspace_id: str | None, user_id: str | None
) -> bool:
    if definition.scope_type == SkillScope.GLOBAL:
        return True
    if getattr(definition.scope_type, "value", definition.scope_type) == "workspace":
        return bool(workspace_id and definition.workspace_id == workspace_id)
    if definition.scope_type == SkillScope.USER:
        return bool(user_id and definition.user_id == user_id)
    return False


def _is_allowed_for_agent(definition: SkillDefinition, agent_id: str) -> bool:
    if not definition.allowed_agent_ids:
        return True
    return agent_id in definition.allowed_agent_ids


def resolve_agent_skill_definitions(
    *,
    workspace_id: str | None,
    user_id: str | None,
    agent_id: str,
) -> tuple[list[SkillDefinition], list[str]]:
    snapshot = get_skill_definition_cache()

    visible_definitions = [
        definition
        for definition in snapshot.definitions
        if _matches_scope(definition, workspace_id, user_id)
        and _is_allowed_for_agent(definition, agent_id)
    ]
    default_skill_ids = [
        definition.skill_id
        for definition in visible_definitions
        if agent_id in definition.default_agent_ids
    ]
    return visible_definitions, default_skill_ids


def get_skill_by_id(db: Session, skill_id: str) -> Skill | None:
    return db.query(Skill).filter(Skill.skill_id == skill_id).first()


def ensure_seeded_skills(
    db: Session | None = None,
) -> dict[str, int]:
    own_session = False
    if db is None:
        db = SessionLocal()
        own_session = True

    created_count = 0
    updated_count = 0
    assignment_count = 0
    synced_skill_ids: set[str] = set()
    try:
        for template in load_seeded_skill_templates():
            existing = (
                db.query(Skill)
                .filter(
                    (Skill.skill_id == template.skill_id) | (Skill.slug == template.slug)
                )
                .first()
            )
            if existing is None:
                existing = Skill(
                    skill_id=template.skill_id,
                    name=template.name,
                    slug=template.slug,
                    summary=template.summary,
                    content=template.content,
                    scope_type=SkillScopeType(template.scope_type.value),
                    workspace_id=template.workspace_id,
                    user_id=template.user_id,
                    created_by="system",
                    is_active=template.is_active,
                    is_public=template.is_public,
                    meta=dict(template.meta),
                )
                db.add(existing)
                db.flush()
                created_count += 1
                synced_skill_ids.add(existing.skill_id)
            elif apply_seeded_skill_template_to_skill(existing, template):
                updated_count += 1
                synced_skill_ids.add(existing.skill_id)

            if reconcile_seeded_skill_assignments(
                db,
                skill_id=existing.skill_id,
                template=template,
            ):
                assignment_count += 1
                synced_skill_ids.add(existing.skill_id)

        if synced_skill_ids:
            db.commit()
            for skill_id in sorted(synced_skill_ids):
                skill = get_skill_by_id(db, skill_id)
                if skill:
                    sync_skill_record(db, skill)
        refresh_skill_definition_cache(db)
        return {
            "created": created_count,
            "updated": updated_count,
            "assignment_updates": assignment_count,
        }
    except (ProgrammingError, SQLAlchemyError) as exc:
        db.rollback()
        logger.warning("Seeded skills sync skipped: %s", exc)
        return {"created": 0, "updated": 0, "assignment_updates": 0}
    finally:
        if own_session:
            db.close()


def resolve_skill_content_for_agent(
    *,
    db: Session,
    skill_id: str,
    workspace_id: str | None,
    user_id: str | None,
    agent_id: str,
) -> str | None:
    definitions, _ = resolve_agent_skill_definitions(
        workspace_id=workspace_id,
        user_id=user_id,
        agent_id=agent_id,
    )
    if not any(definition.skill_id == skill_id for definition in definitions):
        return None

    skill = get_skill_by_id(db, skill_id)
    if not skill or not skill.is_active:
        return None
    return skill.content


def format_skill_definitions_for_prompt(
    skill_definitions: list[SkillDefinition], default_skill_ids: list[str]
) -> str:
    if not skill_definitions:
        return "- No dynamic skills configured."

    default_skill_id_set = set(default_skill_ids)
    rendered_lines = []
    for definition in skill_definitions:
        default_suffix = " [default]" if definition.skill_id in default_skill_id_set else ""
        rendered_lines.append(
            f"- {definition.skill_id}{default_suffix}: {definition.summary}"
        )
    return "\n".join(rendered_lines)


def _format_autonomy_text(autonomy: int | None) -> str:
    labels = {
        1: "Asks before every action",
        2: "Asks on important actions",
        3: "Balanced decision-making",
        4: "Mostly independent",
        5: "Fully autonomous (no input prompts)",
    }
    if autonomy is None:
        return "unknown"
    return labels.get(autonomy, f"Unknown autonomy level ({autonomy})")


def append_skill_prompt_section(
    base_prompt: str,
    skill_definitions: list[SkillDefinition],
    default_skill_ids: list[str],
    *,
    workspace_id: str | None = None,
    user_id: str | None = None,
    request_id: str | None = None,
    conversation_id: str | None = None,
    autonomy: int | None = None,
    current_agent_id: str | None = None,
    include_knowledge_search: bool = False,
) -> str:
    current_date = date.today().isoformat()
    runtime_context_lines = [
        "## Runtime Context",
        f"- current_agent_id: {current_agent_id or 'unknown'}",
        f"- current_date: {current_date}",
        f"- user_id: {user_id or 'unknown'}",
        f"- workspace_id: {workspace_id or 'unknown'}",
        f"- conversation_id: {conversation_id or 'unknown'}",
        f"- request_id: {request_id or 'unknown'}",
        f"- autonomy: {autonomy if autonomy is not None else 'unknown'}",
        f"- autonomy_text: {_format_autonomy_text(autonomy)}",
    ]
    prompt = (
        base_prompt.rstrip()
        + "\n\n## Dynamic Skills\n"
        + "You have access to these configured skills as lightweight definitions.\n"
        + "Call `read_skill` to inspect the full skill content before depending on details.\n"
        + format_skill_definitions_for_prompt(skill_definitions, default_skill_ids)
    )
    if current_agent_id not in {"followup_agent", "conversation_title_agent"}:
        prompt += (
            "\n\n## Memory Retrieval\n"
            "Before solving, if you have `bash_tool` and the answer may depend on stored preferences, profile facts, prior events, deadlines, or recurring constraints, search the mirrored memory files first.\n"
            "Use `bash_tool` with `rg` inside the allowed knowledge roots to inspect relevant memory files under `users/.../memories` and `workspaces/.../memories`.\n"
            "Do not force a memory lookup for every request; use it when prior context could materially change the answer.\n"
            "If stored memory conflicts with the current conversation, trust the current conversation.\n"
            "If memory and the current conversation still do not resolve the ambiguity, ask the user a focused clarification question instead of guessing."
        )
    if include_knowledge_search:
        prompt += "\n\n" + build_knowledge_search_prompt_section(workspace_id, user_id)
    prompt += "\n\n" + "\n".join(runtime_context_lines)
    return prompt


def sync_skill_record(db: Session, skill: Skill) -> None:
    assignments = (
        db.query(SkillAgentAssignment)
        .filter(SkillAgentAssignment.skill_id == skill.skill_id)
        .all()
    )
    if skill.is_active:
        sync_skill_to_mirror(skill, assignments)
    else:
        delete_skill_from_mirror(skill)
