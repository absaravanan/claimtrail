from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Literal, Sequence

from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from cruds.db import (
    AgentMemory,
    AgentTrace,
    MemoryScopeType,
    MemoryStatus,
    MemoryType,
    MessageRequests,
    SessionLocal,
    get_postgres_store,
)
from services.token_credits import token_credit_callback
from services.knowledge_mirror import (
    conversation_root,
    delete_memory_record_from_mirror,
    sync_memory_record_to_mirror,
)
from utils.models import DEFAULT_MODEL, chat_model

logger = logging.getLogger(__name__)

STORE_NAMESPACE_PREFIX = "memories"


@dataclass(frozen=True)
class MemorySearchResult:
    record: AgentMemory
    score: float | None = None


class ExtractedMemoryAction(BaseModel):
    action: Literal["ADD", "UPDATE", "DELETE", "NOOP"] = "NOOP"
    scope_type: Literal["user", "workspace"] = "workspace"
    memory_type: Literal[
        "profile",
        "preference",
        "event",
        "relationship",
        "task_fact",
        "constraint",
        "other",
    ] = "other"
    fact_key: str = Field(
        default="",
        description="Stable key for the fact, such as user.preference.language or workspace.deadline.launch",
    )
    title: str = ""
    content: str = ""
    summary: str = ""
    context: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    valid_at: str | None = None
    expires_at: str | None = None
    source: str = "conversation"
    target_memory_id: str | None = None
    reason: str = ""


class ExtractedMemoryBatch(BaseModel):
    memories: list[ExtractedMemoryAction] = Field(default_factory=list)
    notes: str = ""


def _normalize_text(value: str | None) -> str:
    return " ".join((value or "").strip().lower().split())


def _summarize_content(value: str, limit: int = 120) -> str:
    text = " ".join((value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump())
    if hasattr(value, "dict"):
        return _json_safe(value.dict())
    return str(value)


def _memory_type_from_string(value: str) -> MemoryType:
    mapping = {
        "profile": MemoryType.PROFILE,
        "preference": MemoryType.PREFERENCE,
        "event": MemoryType.EVENT,
        "relationship": MemoryType.RELATIONSHIP,
        "task_fact": MemoryType.TASK_FACT,
        "constraint": MemoryType.CONSTRAINT,
        "other": MemoryType.OTHER,
    }
    return mapping.get((value or "other").lower(), MemoryType.OTHER)


def _scope_type_from_string(value: str) -> MemoryScopeType:
    return MemoryScopeType.USER


def parse_optional_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _build_request_payload(request_row: MessageRequests) -> dict[str, Any]:
    return {
        "request_id": request_row.request_id,
        "conversation_id": request_row.conversation_id,
        "workspace_id": request_row.workspace_id,
        "user_message": request_row.user_message,
        "messages": request_row.messages or [],
        "meta": request_row.meta or {},
    }


def _combined_query_text(request_payload: dict[str, Any]) -> str:
    parts = [request_payload.get("user_message", "")]
    for message in request_payload.get("messages", []):
        if message.get("type") == "message":
            parts.append(str(message.get("content") or ""))
    return "\n".join(part for part in parts if part).strip()


def render_existing_memories(memories: list[AgentMemory]) -> str:
    if not memories:
        return "None"
    lines = []
    for memory in memories:
        lines.append(
            "\n".join(
                [
                    f"- memory_id: {memory.memory_id}",
                    f"  scope_type: {memory.scope_type.value}",
                    f"  memory_type: {memory.memory_type.value}",
                    f"  dedupe_key: {memory.dedupe_key or ''}",
                    f"  title: {memory.title or ''}",
                    f"  content: {memory.content}",
                    f"  context: {memory.context or ''}",
                    f"  status: {memory.status.value}",
                ]
            )
        )
    return "\n".join(lines)


def render_trace_payload(payload: dict[str, Any] | None) -> str:
    if not payload:
        return "No trace available."
    events = payload.get("events") or []
    final_messages = payload.get("final_messages") or []
    lines: list[str] = []
    for event in events[-80:]:
        msg_type = event.get("message_type") or ""
        extra = event.get("extra") or {}
        line = (
            f"- event_type={event.get('event_type')} agent={event.get('agent_name') or event.get('namespace') or ''} "
            f"node={event.get('node_name') or ''} message_type={msg_type} "
            f"content={str(event.get('content') or '')[:2000]}"
        )
        if msg_type == "tool_call" and extra.get("tool_calls"):
            tool_summaries = ", ".join(
                f"{tc.get('name')}({json.dumps(tc.get('args', {}))[:500]})"
                for tc in extra["tool_calls"]
            )
            line += f" tool_calls=[{tool_summaries}]"
        elif msg_type == "tool_result" and extra.get("tool_call_id"):
            line += f" tool_call_id={extra['tool_call_id']}"
        lines.append(line)
    if final_messages:
        lines.append("Final messages:")
        for message in final_messages[-10:]:
            lines.append(
                f"- type={message.get('type')} role={message.get('role')} content={str(message.get('content') or '')[:2000]}"
            )
    return "\n".join(lines) or "No trace events captured."


def memory_namespace(
    scope_type: MemoryScopeType | str,
    *,
    workspace_id: str | None = None,
    user_id: str | None = None,
) -> tuple[str, str]:
    normalized_scope = (
        scope_type.value if isinstance(scope_type, MemoryScopeType) else str(scope_type)
    ).lower()
    if normalized_scope == "user":
        if not user_id:
            raise ValueError("user_id is required for user-scoped memories")
        return (STORE_NAMESPACE_PREFIX, f"user:{user_id}")
    if not workspace_id:
        raise ValueError("workspace_id is required for workspace-scoped memories")
    return (STORE_NAMESPACE_PREFIX, f"workspace:{workspace_id}")


def build_memory_dedupe_key(
    *,
    scope_type: MemoryScopeType | str,
    workspace_id: str | None = None,
    user_id: str | None = None,
    memory_type: MemoryType = MemoryType.OTHER,
    fact_key: str | None = None,
    title: str | None = None,
    content: str | None = None,
) -> str:
    normalized_scope = (
        scope_type.value if isinstance(scope_type, MemoryScopeType) else str(scope_type)
    ).lower()
    scope_id = user_id if normalized_scope == "user" else workspace_id
    base = fact_key or _normalize_text(title) or _normalize_text(content)
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    return f"{normalized_scope}:{scope_id}:{memory_type.value}:{digest}"


def _serialize_memory_for_store(record: AgentMemory) -> dict[str, Any]:
    return {
        "memory_id": record.memory_id,
        "scope_type": record.scope_type.value,
        "workspace_id": record.workspace_id,
        "user_id": record.user_id,
        "memory_type": record.memory_type.value,
        "title": record.title,
        "summary": record.summary,
        "content": record.content,
        "context": record.context,
        "status": record.status.value,
        "confidence": record.confidence,
        "valid_at": record.valid_at.isoformat() if record.valid_at else None,
        "expires_at": record.expires_at.isoformat() if record.expires_at else None,
        "source_conversation_id": record.source_conversation_id,
        "source_request_id": record.source_request_id,
        "source_trace_id": record.source_trace_id,
        "meta": record.meta or {},
    }


def _sync_record_to_store(record: AgentMemory) -> None:
    store = get_postgres_store()
    store.put(
        memory_namespace(
            record.scope_type,
            workspace_id=record.workspace_id,
            user_id=record.user_id,
        ),
        key=record.memory_id,
        value=_serialize_memory_for_store(record),
    )


def _delete_record_from_store(record: AgentMemory) -> None:
    store = get_postgres_store()
    store.delete(
        memory_namespace(
            record.scope_type,
            workspace_id=record.workspace_id,
            user_id=record.user_id,
        ),
        key=record.memory_id,
    )


def _active_query(
    db: Session,
    *,
    scope_type: MemoryScopeType | None = None,
    workspace_id: str | None = None,
    user_id: str | None = None,
) -> Any:
    query = db.query(AgentMemory).filter(AgentMemory.status != MemoryStatus.DELETED)
    if scope_type:
        query = query.filter(AgentMemory.scope_type == scope_type)
    if workspace_id:
        query = query.filter(AgentMemory.workspace_id == workspace_id)
    if user_id:
        query = query.filter(AgentMemory.user_id == user_id)
    return query


def get_memory_record(db: Session, memory_id: str) -> AgentMemory | None:
    return db.query(AgentMemory).filter(AgentMemory.memory_id == str(memory_id)).first()


def get_memory_by_dedupe_key(
    db: Session,
    *,
    scope_type: MemoryScopeType,
    dedupe_key: str,
    workspace_id: str | None = None,
    user_id: str | None = None,
) -> AgentMemory | None:
    return (
        _active_query(
            db,
            scope_type=scope_type,
            workspace_id=workspace_id,
            user_id=user_id,
        )
        .filter(AgentMemory.dedupe_key == dedupe_key)
        .order_by(AgentMemory.updated_at.desc())
        .first()
    )


def list_memory_records(
    db: Session,
    *,
    scope_type: MemoryScopeType | None = None,
    workspace_id: str | None = None,
    user_id: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> list[AgentMemory]:
    return (
        _active_query(
            db,
            scope_type=scope_type,
            workspace_id=workspace_id,
            user_id=user_id,
        )
        .order_by(AgentMemory.updated_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


def count_memory_records(
    db: Session,
    *,
    scope_type: MemoryScopeType | None = None,
    workspace_id: str | None = None,
    user_id: str | None = None,
) -> int:
    return (
        _active_query(
            db,
            scope_type=scope_type,
            workspace_id=workspace_id,
            user_id=user_id,
        )
        .count()
    )


def find_relevant_memory_records(
    db: Session,
    *,
    query: str,
    workspace_id: str | None = None,
    user_id: str | None = None,
    limit: int = 5,
    include_user_scope: bool = True,
    include_workspace_scope: bool = True,
) -> list[MemorySearchResult]:
    query = (query or "").strip()
    ranked: list[MemorySearchResult] = []
    seen_ids: set[str] = set()
    store = get_postgres_store()

    namespaces: list[tuple[str, str]] = []
    if include_user_scope and user_id:
        namespaces.append(memory_namespace(MemoryScopeType.USER, user_id=user_id))
    if include_workspace_scope and workspace_id:
        namespaces.append(memory_namespace("workspace", workspace_id=workspace_id))

    if query and namespaces:
        for namespace in namespaces:
            for item in store.search(namespace, query=query, limit=limit):
                record = get_memory_record(db, str(item.key))
                if not record or record.status == MemoryStatus.DELETED:
                    continue
                if record.memory_id in seen_ids:
                    continue
                ranked.append(
                    MemorySearchResult(record=record, score=getattr(item, "score", None))
                )
                seen_ids.add(record.memory_id)

    if ranked:
        ranked.sort(key=lambda result: result.score or 0.0, reverse=True)
        return ranked[:limit]

    filters: list[Any] = []
    if query:
        like_query = f"%{query}%"
        filters.append(
            or_(
                AgentMemory.title.ilike(like_query),
                AgentMemory.summary.ilike(like_query),
                AgentMemory.content.ilike(like_query),
                AgentMemory.context.ilike(like_query),
            )
        )

    fallback_query = _active_query(db)
    if user_id and workspace_id:
        fallback_query = fallback_query.filter(
            or_(AgentMemory.user_id == user_id, AgentMemory.workspace_id == workspace_id)
        )
    elif user_id:
        fallback_query = fallback_query.filter(AgentMemory.user_id == user_id)
    elif workspace_id:
        fallback_query = fallback_query.filter(AgentMemory.workspace_id == workspace_id)
    for condition in filters:
        fallback_query = fallback_query.filter(condition)

    rows = fallback_query.order_by(AgentMemory.updated_at.desc()).limit(limit).all()
    return [MemorySearchResult(record=row, score=None) for row in rows]


def format_memory_results(results: Sequence[MemorySearchResult]) -> str:
    if not results:
        return "<data>\nNone\n</data>"

    blocks: list[str] = []
    for result in results:
        row = result.record
        parts = [
            f"<id>{row.memory_id}</id>",
            f"<scope>{row.scope_type.value}</scope>",
            f"<memory_type>{row.memory_type.value}</memory_type>",
        ]
        if row.title:
            parts.append(f"<title>{row.title}</title>")
        parts.append(f"<content>{row.content}</content>")
        if row.context:
            parts.append(f"<context>{row.context}</context>")
        if row.summary:
            parts.append(f"<summary>{row.summary}</summary>")
        if row.confidence is not None:
            parts.append(f"<confidence>{row.confidence:.2f}</confidence>")
        if result.score is not None:
            parts.append(f"<score>{result.score:.4f}</score>")
        blocks.append("<memory>\n" + "\n".join(parts) + "\n</memory>")
    return "<data>\n" + "\n".join(blocks) + "\n</data>"


def create_or_update_memory_record(
    db: Session,
    *,
    scope_type: MemoryScopeType,
    workspace_id: str | None = None,
    user_id: str | None = None,
    memory_type: MemoryType = MemoryType.OTHER,
    title: str | None = None,
    content: str,
    context: str = "",
    summary: str | None = None,
    source: str | None = None,
    confidence: float = 0.5,
    valid_at: datetime | None = None,
    expires_at: datetime | None = None,
    dedupe_key: str | None = None,
    memory_id: str | None = None,
    source_conversation_id: str | None = None,
    source_request_id: str | None = None,
    source_trace_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> AgentMemory:
    dedupe_key = dedupe_key or build_memory_dedupe_key(
        scope_type=scope_type,
        workspace_id=workspace_id,
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        content=content,
    )

    record: AgentMemory | None = None
    if memory_id:
        record = get_memory_record(db, memory_id)
    if record is None:
        record = (
            _active_query(
                db,
                scope_type=scope_type,
                workspace_id=workspace_id,
                user_id=user_id,
            )
            .filter(AgentMemory.dedupe_key == dedupe_key)
            .order_by(AgentMemory.updated_at.desc())
            .first()
        )

    if record is None:
        record = AgentMemory(
            memory_id=str(memory_id or uuid.uuid4()),
            scope_type=scope_type,
            workspace_id=workspace_id,
            user_id=user_id,
            memory_type=memory_type,
        )
        db.add(record)

    record.title = (title or "").strip()
    record.summary = (summary or _summarize_content(content)).strip()
    record.content = content.strip()
    record.context = (context or "").strip()
    record.source = source
    record.dedupe_key = dedupe_key
    record.confidence = max(0.0, min(confidence, 1.0))
    record.status = MemoryStatus.ACTIVE
    record.valid_at = valid_at
    record.expires_at = expires_at
    record.source_conversation_id = source_conversation_id
    record.source_request_id = source_request_id
    record.source_trace_id = source_trace_id
    merged_meta = dict(record.meta or {})
    if meta:
        merged_meta.update(meta)
    record.meta = merged_meta

    db.flush()
    return record


def mark_memory_deleted(
    db: Session, record: AgentMemory, *, reason: str | None = None
) -> None:
    record.status = MemoryStatus.DELETED
    if reason:
        meta = dict(record.meta or {})
        meta["delete_reason"] = reason
        record.meta = meta
    db.flush()


def persist_memory_side_effects(record: AgentMemory) -> None:
    if record.status == MemoryStatus.DELETED:
        _delete_record_from_store(record)
        delete_memory_record_from_mirror(record)
        return
    _sync_record_to_store(record)
    sync_memory_record_to_mirror(record)


def upsert_memory_record(
    *,
    scope_type: MemoryScopeType,
    workspace_id: str | None = None,
    user_id: str | None = None,
    memory_type: MemoryType = MemoryType.OTHER,
    title: str | None = None,
    content: str,
    context: str = "",
    summary: str | None = None,
    source: str | None = None,
    confidence: float = 0.5,
    valid_at: datetime | None = None,
    expires_at: datetime | None = None,
    dedupe_key: str | None = None,
    memory_id: str | None = None,
    source_conversation_id: str | None = None,
    source_request_id: str | None = None,
    source_trace_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> AgentMemory:
    db = SessionLocal()
    try:
        record = create_or_update_memory_record(
            db,
            scope_type=scope_type,
            workspace_id=workspace_id,
            user_id=user_id,
            memory_type=memory_type,
            title=title,
            content=content,
            context=context,
            summary=summary,
            source=source,
            confidence=confidence,
            valid_at=valid_at,
            expires_at=expires_at,
            dedupe_key=dedupe_key,
            memory_id=memory_id,
            source_conversation_id=source_conversation_id,
            source_request_id=source_request_id,
            source_trace_id=source_trace_id,
            meta=meta,
        )
        db.commit()
        db.refresh(record)
        persist_memory_side_effects(record)
        return record
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_memory_record(
    memory_id: str, *, reason: str | None = None
) -> AgentMemory | None:
    db = SessionLocal()
    try:
        record = get_memory_record(db, memory_id)
        if record is None:
            return None
        mark_memory_deleted(db, record, reason=reason)
        db.commit()
        db.refresh(record)
        persist_memory_side_effects(record)
        return record
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_memory_by_dedupe_key(
    *,
    scope_type: MemoryScopeType,
    dedupe_key: str,
    workspace_id: str | None = None,
    user_id: str | None = None,
    reason: str | None = None,
) -> AgentMemory | None:
    db = SessionLocal()
    try:
        record = get_memory_by_dedupe_key(
            db,
            scope_type=scope_type,
            dedupe_key=dedupe_key,
            workspace_id=workspace_id,
            user_id=user_id,
        )
        if record is None:
            return None
        mark_memory_deleted(db, record, reason=reason)
        db.commit()
        db.refresh(record)
        persist_memory_side_effects(record)
        return record
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_scope_memories(
    *,
    scope_type: MemoryScopeType,
    workspace_id: str | None = None,
    user_id: str | None = None,
    reason: str | None = None,
) -> int:
    db = SessionLocal()
    try:
        rows = list_memory_records(
            db,
            scope_type=scope_type,
            workspace_id=workspace_id,
            user_id=user_id,
            limit=100000,
            offset=0,
        )
        for row in rows:
            mark_memory_deleted(db, row, reason=reason)
        db.commit()
        for row in rows:
            persist_memory_side_effects(row)
        return len(rows)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def recent_memories_for_scope(
    *,
    workspace_id: str | None,
    user_id: str | None,
    limit: int = 10,
) -> list[AgentMemory]:
    db = SessionLocal()
    try:
        return list_memory_records(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            limit=limit,
            offset=0,
        )
    finally:
        db.close()


def reindex_memory_records(records: Iterable[AgentMemory]) -> None:
    for record in records:
        try:
            persist_memory_side_effects(record)
        except Exception as exc:
            logger.warning("Failed to reindex memory %s: %s", record.memory_id, exc)


def trace_file_path(
    workspace_id: str | None, conversation_id: str | None, request_id: str
) -> Path | None:
    root = conversation_root(workspace_id, conversation_id)
    if root is None:
        return None
    trace_dir = root / "traces"
    trace_dir.mkdir(parents=True, exist_ok=True)
    return trace_dir / f"{request_id}.json"


def save_agent_trace(
    *,
    request_id: str,
    conversation_id: str | None,
    workspace_id: str | None,
    user_id: str | None,
    agent_id: str | None,
    payload: dict[str, Any],
    meta: dict[str, Any] | None = None,
) -> None:
    if not conversation_id:
        logger.warning(
            "Skipping trace persistence for %s because conversation_id is missing",
            request_id,
        )
        return

    safe_payload = _json_safe(payload)
    safe_meta = _json_safe(meta or {})

    db = SessionLocal()
    try:
        trace = db.query(AgentTrace).filter(AgentTrace.request_id == request_id).first()
        if trace is None:
            trace = AgentTrace(
                request_id=request_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                user_id=user_id,
                agent_id=agent_id,
            )
            db.add(trace)
        trace.conversation_id = conversation_id
        trace.workspace_id = workspace_id
        trace.user_id = user_id
        trace.agent_id = agent_id
        trace.payload = safe_payload
        trace.meta = safe_meta
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    path = trace_file_path(workspace_id, conversation_id, request_id)
    if path is None:
        return
    try:
        path.write_text(
            json.dumps(
                {
                    "request_id": request_id,
                    "conversation_id": conversation_id,
                    "workspace_id": workspace_id,
                    "user_id": user_id,
                    "agent_id": agent_id,
                    "meta": safe_meta,
                    "payload": safe_payload,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    except Exception as exc:
        logger.warning("Failed to write trace file for %s: %s", request_id, exc)


def load_agent_trace(request_id: str) -> AgentTrace | None:
    db = SessionLocal()
    try:
        return db.query(AgentTrace).filter(AgentTrace.request_id == request_id).first()
    finally:
        db.close()


def extract_memory_actions(
    *,
    request_payload: dict[str, Any],
    trace_payload: dict[str, Any] | None,
    existing_memories: list[AgentMemory],
    llm_model: str | None = None,
    user_id: str | None = None,
    workspace_id: str | None = None,
    conversation_id: str | None = None,
    request_id: str | None = None,
) -> ExtractedMemoryBatch:
    model = chat_model(llm_model or DEFAULT_MODEL).with_structured_output(
        ExtractedMemoryBatch
    )
    prompt = f"""
You are a long-term memory extraction engine for a multi-agent system.

Your job:
- Extract only durable information worth remembering across turns.
- Use the current conversation as the freshest truth.
- If existing memory contradicts the current conversation, prefer the conversation and emit UPDATE or DELETE actions.
- If the information is transient, speculative, or not useful later, emit NOOP by omitting it.
- Keep memory count small and high precision.

Memory scope:
- user: personal profile, stable preferences, recurring habits, personal events.
- workspace: project facts, constraints, decisions, deadlines, shared plans.

Action rules:
- ADD when a new durable memory should be stored.
- UPDATE when a durable memory already exists but should be refreshed to the latest truth.
- DELETE when the current conversation clearly invalidates a prior stored memory.
- NOOP for everything else.

Fact key rules:
- Provide a stable `fact_key` for ADD/UPDATE/DELETE.
- Reuse the same fact key across corrections, for example `user.preference.language` or `workspace.project.launch_date`.

Existing memories:
{render_existing_memories(existing_memories)}

Request metadata:
{request_payload}

Trace:
{render_trace_payload(trace_payload)}
"""
    try:
        return model.invoke(
            prompt,
            config={
                "callbacks": [
                    token_credit_callback(
                        user_id=user_id,
                        workspace_id=workspace_id,
                        conversation_id=conversation_id,
                        request_id=request_id,
                        agent_id="memory_extraction_agent",
                        model=llm_model or DEFAULT_MODEL,
                    )
                ],
                "metadata": {
                    "user_id": user_id,
                    "workspace_id": workspace_id,
                    "conversation_id": conversation_id,
                    "request_id": request_id,
                    "agent_id": "memory_extraction_agent",
                    "llm_model": llm_model,
                },
            },
        )
    except Exception as exc:
        logger.warning("Memory extraction failed: %s", exc)
        return ExtractedMemoryBatch(memories=[], notes=f"Extractor failure: {exc}")


def extract_memories_for_request(
    source_request_id: str,
    *,
    trigger_type: str = "conversation_end",
    trigger_ref: str | None = None,
    trigger_agent_id: str | None = None,
) -> dict[str, Any]:
    db = SessionLocal()
    try:
        request_row = (
            db.query(MessageRequests)
            .filter(MessageRequests.request_id == source_request_id)
            .first()
        )
        if request_row is None:
            raise ValueError(f"Source request {source_request_id} not found")
        trace_row = (
            db.query(AgentTrace)
            .filter(AgentTrace.request_id == source_request_id)
            .first()
        )
        request_payload = _build_request_payload(request_row)
    finally:
        db.close()

    user_id = request_payload["meta"].get("user_id")
    workspace_id = request_payload.get("workspace_id")
    query_text = _combined_query_text(request_payload)

    db = SessionLocal()
    try:
        existing_memories = [
            result.record
            for result in find_relevant_memory_records(
                db,
                query=query_text,
                workspace_id=workspace_id,
                user_id=user_id,
                limit=8,
            )
        ]
    finally:
        db.close()

    batch = extract_memory_actions(
        request_payload=request_payload,
        trace_payload=trace_row.payload if trace_row else None,
        existing_memories=existing_memories,
        llm_model=request_payload["meta"].get("llm_model"),
        user_id=user_id,
        workspace_id=workspace_id,
        conversation_id=request_payload.get("conversation_id"),
        request_id=request_payload.get("request_id"),
    )

    applied = 0
    for candidate in batch.memories:
        action = candidate.action.upper()
        if action == "NOOP":
            continue

        scope_type = _scope_type_from_string(candidate.scope_type)
        memory_type = _memory_type_from_string(candidate.memory_type)
        scoped_user_id = user_id if scope_type.value == "user" else None
        scoped_workspace_id = workspace_id if scope_type.value == "workspace" else None
        dedupe_key = build_memory_dedupe_key(
            scope_type=scope_type,
            workspace_id=scoped_workspace_id,
            user_id=scoped_user_id,
            memory_type=memory_type,
            fact_key=candidate.fact_key or None,
            title=candidate.title or None,
            content=candidate.content or None,
        )

        if action == "DELETE":
            deleted = None
            if candidate.target_memory_id:
                deleted = delete_memory_record(
                    candidate.target_memory_id,
                    reason=candidate.reason or "extractor_delete",
                )
            if deleted is None:
                deleted = delete_memory_by_dedupe_key(
                    scope_type=scope_type,
                    workspace_id=scoped_workspace_id,
                    user_id=scoped_user_id,
                    dedupe_key=dedupe_key,
                    reason=candidate.reason or "extractor_delete",
                )
            if deleted is not None:
                applied += 1
            continue

        if not candidate.content.strip():
            continue

        upsert_memory_record(
            scope_type=scope_type,
            workspace_id=scoped_workspace_id,
            user_id=scoped_user_id,
            memory_type=memory_type,
            title=candidate.title or candidate.fact_key or "",
            summary=candidate.summary or candidate.content,
            content=candidate.content,
            context=candidate.context,
            source=candidate.source or "conversation",
            confidence=candidate.confidence,
            valid_at=parse_optional_datetime(candidate.valid_at),
            expires_at=parse_optional_datetime(candidate.expires_at),
            dedupe_key=dedupe_key,
            memory_id=candidate.target_memory_id,
            source_conversation_id=request_payload["conversation_id"],
            source_request_id=request_payload["request_id"],
            source_trace_id=request_payload["request_id"],
            meta={
                "fact_key": candidate.fact_key,
                "extractor_action": action.lower(),
                "extractor_reason": candidate.reason,
                "trigger_type": trigger_type,
                "trigger_ref": trigger_ref,
                "trigger_agent_id": trigger_agent_id,
            },
        )
        applied += 1

    return {
        "source_request_id": source_request_id,
        "conversation_id": request_payload["conversation_id"],
        "workspace_id": workspace_id,
        "user_id": user_id,
        "applied_memory_changes": applied,
        "notes": batch.notes,
        "trigger_type": trigger_type,
        "trigger_ref": trigger_ref,
        "trigger_agent_id": trigger_agent_id,
    }


__all__ = [
    "ExtractedMemoryAction",
    "ExtractedMemoryBatch",
    "MemorySearchResult",
    "build_memory_dedupe_key",
    "count_memory_records",
    "delete_memory_by_dedupe_key",
    "delete_memory_record",
    "delete_scope_memories",
    "extract_memories_for_request",
    "extract_memory_actions",
    "find_relevant_memory_records",
    "format_memory_results",
    "list_memory_records",
    "load_agent_trace",
    "memory_namespace",
    "parse_optional_datetime",
    "recent_memories_for_scope",
    "reindex_memory_records",
    "save_agent_trace",
    "upsert_memory_record",
]
