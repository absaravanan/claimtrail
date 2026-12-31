from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from cruds.db import (
    AgentMemory,
    DocumentRecord,
    FileRecord,
    MemoryScopeType,
    MemoryStatus,
    MemoryType,
    Skill,
    SkillAgentAssignment,
    SkillScopeType,
    Workspaces,
)
from settings import (
    AGENT_DATA_DIR,
    AGENT_KNOWLEDGE_DIR,
    CONVERSATIONS_DIR,
    DEFAULT_WORKSPACE_ID,
)

logger = logging.getLogger(__name__)

AGENT_DATA_ROOT = Path(AGENT_DATA_DIR)
KNOWLEDGE_ROOT = Path(AGENT_KNOWLEDGE_DIR)
CONVERSATIONS_ROOT = Path(CONVERSATIONS_DIR)


def ensure_knowledge_mirror_root() -> Path:
    KNOWLEDGE_ROOT.mkdir(parents=True, exist_ok=True)
    return KNOWLEDGE_ROOT


def global_knowledge_root() -> Path:
    return ensure_knowledge_mirror_root() / "global"


def workspace_knowledge_root(workspace_id: str) -> Path:
    return ensure_knowledge_mirror_root() / "workspaces" / str(workspace_id)


def user_knowledge_root(user_id: str) -> Path:
    return ensure_knowledge_mirror_root() / "users" / str(user_id)


def conversation_root(workspace_id: str | None, conversation_id: str | None) -> Path | None:
    if not conversation_id:
        return None
    resolved_workspace_id = str(workspace_id or "default")
    return (CONVERSATIONS_ROOT / resolved_workspace_id / str(conversation_id)).resolve()


def knowledge_search_roots(
    workspace_id: str | None,
    user_id: str | None,
) -> tuple[Path, ...]:
    roots = [global_knowledge_root()]
    if workspace_id:
        roots.append(workspace_knowledge_root(workspace_id))
    if user_id:
        roots.append(user_knowledge_root(user_id))
    return tuple(root.resolve() for root in roots)


def build_knowledge_search_prompt_section(
    workspace_id: str | None,
    user_id: str | None,
) -> str:
    roots = knowledge_search_roots(workspace_id, user_id)
    lines = [
        "## Centralized Knowledge Mirror",
        f"The shared agent data root is `{AGENT_DATA_ROOT}`.",
        "Use `bash_tool` with `rg`, `ls`, `cat`, and related safe commands to search mirrored knowledge when you need holistic context across skills, memories, and domain knowledge.",
        "Accessible knowledge roots:",
    ]
    lines.extend(f"- {root}" for root in roots)
    lines.append(
        "Inspect raw mirrors under `domain_knowledge` for source evidence. Prefer `read_skill` for authoritative full skill content, and use filesystem search for discovery and cross-source investigation."
    )
    return "\n".join(lines)


def _category_dir(root: Path, category: str) -> Path:
    directory = root / category
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _frontmatter(metadata: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in metadata.items():
        lines.append(f"{key}: {json.dumps(value, sort_keys=True)}")
    lines.append("---")
    return "\n".join(lines)


def _write_markdown_entry(
    directory: Path,
    entry_id: str,
    metadata: dict[str, Any],
    sections: list[tuple[str, str]],
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{entry_id}.md"
    parts = [_frontmatter(metadata)]
    for heading, body in sections:
        if not body:
            continue
        parts.append(f"## {heading}\n{body.strip()}")
    path.write_text("\n\n".join(parts).strip() + "\n", encoding="utf-8")
    _refresh_index_file(directory)
    return path


def _delete_markdown_entry(directory: Path, entry_id: str) -> None:
    path = directory / f"{entry_id}.md"
    if path.exists():
        path.unlink()
    if directory.exists():
        _refresh_index_file(directory)


def _refresh_index_file(directory: Path) -> None:
    if not directory.exists():
        return
    entries = []
    for file_path in sorted(directory.glob("*.md")):
        stat = file_path.stat()
        entries.append(
            {
                "file": file_path.name,
                "path": str(file_path),
                "size_bytes": stat.st_size,
                "updated_at": stat.st_mtime,
            }
        )
    (directory / "index.json").write_text(
        json.dumps({"entries": entries}, indent=2) + "\n",
        encoding="utf-8",
    )


def _skill_scope_root(skill: Skill) -> Path:
    if skill.scope_type == SkillScopeType.GLOBAL:
        return global_knowledge_root()
    if skill.scope_type == SkillScopeType.USER and skill.user_id:
        return user_knowledge_root(skill.user_id)
    return workspace_knowledge_root(skill.workspace_id or DEFAULT_WORKSPACE_ID)


def sync_skill_to_mirror(skill: Skill, assignments: list[SkillAgentAssignment]) -> Path:
    delete_skill_from_mirror(skill)
    root = _skill_scope_root(skill)
    allow_agent_ids = sorted(
        row.agent_id for row in assignments if row.assignment_type.value == "allow"
    )
    default_agent_ids = sorted(
        row.agent_id
        for row in assignments
        if row.assignment_type.value == "default_load"
    )
    metadata = {
        "kind": "skill",
        "skill_id": skill.skill_id,
        "name": skill.name,
        "slug": skill.slug,
        "scope_type": skill.scope_type.value,
        "workspace_id": skill.workspace_id,
        "user_id": skill.user_id,
        "created_by": skill.created_by,
        "allowed_agent_ids": allow_agent_ids,
        "default_agent_ids": default_agent_ids,
        "is_public": skill.is_public,
        "is_active": skill.is_active,
        "meta": skill.meta or {},
    }
    return _write_markdown_entry(
        _category_dir(root, "skills"),
        skill.skill_id,
        metadata,
        [
            ("Summary", skill.summary or ""),
            ("Content", skill.content),
        ],
    )


def delete_skill_from_mirror(skill: Skill) -> None:
    root = ensure_knowledge_mirror_root()
    for path in root.glob(f"**/skills/{skill.skill_id}.md"):
        path.unlink(missing_ok=True)
        _refresh_index_file(path.parent)


def sync_memory_to_mirror(
    workspace_id: str,
    memory_id: str,
    content: str,
    context: str,
    *,
    meta: dict[str, Any] | None = None,
) -> Path:
    synthetic_memory = AgentMemory(
        memory_id=memory_id,
        scope_type=MemoryScopeType.USER,
        workspace_id=workspace_id,
        user_id=workspace_id,
        memory_type=MemoryType.OTHER,
        title="",
        summary="",
        content=content,
        context=context or "",
        source=None,
        dedupe_key=None,
        confidence=0.5,
        status=MemoryStatus.ACTIVE,
        valid_at=None,
        expires_at=None,
        source_conversation_id=None,
        source_request_id=None,
        source_trace_id=None,
        meta=meta or {},
    )
    return sync_memory_record_to_mirror(synthetic_memory)


def _memory_root_for_record(record: AgentMemory) -> Path:
    if record.scope_type == MemoryScopeType.USER:
        return user_knowledge_root(record.user_id or "unknown")
    return workspace_knowledge_root(record.workspace_id or DEFAULT_WORKSPACE_ID)


def sync_memory_record_to_mirror(record: AgentMemory) -> Path:
    metadata = {
        "kind": "memory",
        "memory_id": record.memory_id,
        "scope_type": record.scope_type.value,
        "workspace_id": record.workspace_id,
        "user_id": record.user_id,
        "memory_type": record.memory_type.value
        if hasattr(record.memory_type, "value")
        else str(record.memory_type),
        "status": record.status.value if hasattr(record.status, "value") else str(record.status),
        "title": record.title,
        "source": record.source,
        "confidence": record.confidence,
        "valid_at": record.valid_at.isoformat() if record.valid_at else None,
        "expires_at": record.expires_at.isoformat() if record.expires_at else None,
        "source_conversation_id": record.source_conversation_id,
        "source_request_id": record.source_request_id,
        "source_trace_id": record.source_trace_id,
        "meta": record.meta or {},
    }
    sections = [
        ("Summary", record.summary or ""),
        ("Content", record.content),
        ("Context", record.context or ""),
    ]
    evidence = []
    if record.source_conversation_id:
        evidence.append(f"- conversation_id: {record.source_conversation_id}")
    if record.source_request_id:
        evidence.append(f"- request_id: {record.source_request_id}")
    if record.source_trace_id:
        evidence.append(f"- trace_id: {record.source_trace_id}")
    if evidence:
        sections.append(("Evidence", "\n".join(evidence)))
    return _write_markdown_entry(
        _category_dir(_memory_root_for_record(record), "memories"),
        record.memory_id,
        metadata,
        sections,
    )


def delete_memory_from_mirror(workspace_id: str, memory_id: str) -> None:
    _delete_markdown_entry(
        _category_dir(workspace_knowledge_root(workspace_id), "memories"),
        memory_id,
    )


def delete_memory_record_from_mirror(record: AgentMemory) -> None:
    _delete_markdown_entry(
        _category_dir(_memory_root_for_record(record), "memories"),
        record.memory_id,
    )


def clear_workspace_memories_from_mirror(workspace_id: str) -> None:
    memory_dir = workspace_knowledge_root(workspace_id) / "memories"
    if memory_dir.exists():
        shutil.rmtree(memory_dir)


def clear_user_memories_from_mirror(user_id: str) -> None:
    memory_dir = user_knowledge_root(user_id) / "memories"
    if memory_dir.exists():
        shutil.rmtree(memory_dir)


def sync_document_to_mirror(
    record: DocumentRecord,
    text_content: str,
    *,
    file_path: str | None = None,
) -> Path:
    workspace_id = record.workspace_id or DEFAULT_WORKSPACE_ID
    metadata = {
        "kind": "domain_knowledge",
        "document_id": record.data_id,
        "workspace_id": workspace_id,
        "file_id": record.file_id,
        "title": record.title,
        "file_type": record.file_type,
        "source_file_name": record.source_file_name,
        "tags": record.table_name_synonyms or [],
        "description": record.description,
        "source_path": file_path,
        "meta": record.meta or {},
    }
    return _write_markdown_entry(
        _category_dir(workspace_knowledge_root(workspace_id), "domain_knowledge"),
        str(record.data_id),
        metadata,
        [
            ("Description", record.description or ""),
            ("ExtractedText", text_content),
        ],
    )


def delete_document_from_mirror(workspace_id: str | None, document_id: int) -> None:
    resolved_workspace_id = workspace_id or DEFAULT_WORKSPACE_ID
    _delete_markdown_entry(
        _category_dir(
            workspace_knowledge_root(resolved_workspace_id),
            "domain_knowledge",
        ),
        str(document_id),
    )


def rebuild_skill_mirrors(db: Session) -> int:
    count = 0
    skills = db.query(Skill).filter(Skill.is_active.is_(True)).all()
    for skill in skills:
        assignments = (
            db.query(SkillAgentAssignment)
            .filter(SkillAgentAssignment.skill_id == skill.skill_id)
            .all()
        )
        sync_skill_to_mirror(skill, assignments)
        count += 1
    return count


def rebuild_memory_mirrors(db: Session) -> int:
    count = 0
    workspace_ids = {
        row.workspace_id for row in db.query(Workspaces.workspace_id).all() if row.workspace_id
    }
    workspace_ids.add(DEFAULT_WORKSPACE_ID)
    for workspace_id in workspace_ids:
        clear_workspace_memories_from_mirror(workspace_id)
    user_ids = {
        row.user_id
        for row in db.query(AgentMemory.user_id).filter(AgentMemory.user_id.isnot(None)).all()
        if row.user_id
    }
    for user_id in user_ids:
        clear_user_memories_from_mirror(user_id)

    rows = (
        db.query(AgentMemory)
        .filter(AgentMemory.status != MemoryStatus.DELETED)
        .order_by(AgentMemory.updated_at.desc())
        .all()
    )
    for row in rows:
        sync_memory_record_to_mirror(row)
        count += 1
    return count


def rebuild_document_mirrors(db: Session) -> int:
    count = 0
    from services.document_processor import analyze_content

    rows = (
        db.query(DocumentRecord, FileRecord)
        .join(FileRecord, FileRecord.file_id == DocumentRecord.file_id)
        .filter(DocumentRecord.is_active.is_(True), FileRecord.is_active.is_(True))
        .all()
    )
    for document, file_record in rows:
        try:
            _, text_content = analyze_content(
                file_record.location_reference,
                file_record.source_reference,
            )
        except Exception as exc:
            logger.warning(
                "Skipping document mirror rebuild for %s: %s",
                document.data_id,
                exc,
            )
            continue
        sync_document_to_mirror(
            document,
            text_content,
            file_path=file_record.location_reference,
        )
        count += 1
    return count


def rebuild_knowledge_mirror(db: Session) -> dict[str, int]:
    root = ensure_knowledge_mirror_root()
    if root.exists():
        shutil.rmtree(root)
    ensure_knowledge_mirror_root()
    return {
        "skills": rebuild_skill_mirrors(db),
        "memories": rebuild_memory_mirrors(db),
        "domain_knowledge": rebuild_document_mirrors(db),
    }
