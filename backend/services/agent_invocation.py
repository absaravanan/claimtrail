from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from agents.registry import get_registered_agent
from cruds.db import (
    ConversationMessages,
    Conversations,
    MessageRequestStatus,
    MessageRequests,
    SessionLocal,
)
from utils.response_text import extract_final_reply_text
from services.conversation_responses import extract_structured_output_from_content
from services.token_credits import assert_user_has_credit


logger = logging.getLogger(__name__)
HIDE_FROM_CONVERSATION_LIST_META_KEY = "hide_from_conversation_list"


@dataclass
class AgentInvocationResult:
    agent_id: str
    request_payload: Any
    messages: Any
    structured_response: Any = None


def build_invocation_thread_id(
    agent_id: str,
    conversation_id: str | None,
    *,
    background: bool,
) -> str | None:
    # Background agents (e.g. memory_extraction) must NOT share the
    # supervisor's LangGraph checkpoint thread. Reusing the same thread_id
    # causes them to inherit interrupted tool-call state, which breaks
    # OpenAI's message ordering contract.
    return f"bg-{agent_id}-{uuid4()}" if background else conversation_id


def validate_and_normalize_agent_request(
    agent_id: str,
    data: dict[str, Any],
):
    agent_registration = get_registered_agent(agent_id)
    validated_request = agent_registration.request_model.model_validate(
        {**data, "agent_id": agent_id}
    )
    request_payload = agent_registration.normalize_request(validated_request)
    return agent_registration, request_payload


def _extract_user_message(request_payload: Any) -> str:
    messages = getattr(request_payload, "messages", None) or []
    for message in reversed(messages):
        if getattr(message, "role", None) == "user":
            content = getattr(message, "content", "")
            if content:
                return content
    if not messages:
        return ""
    return getattr(messages[-1], "content", "") or ""


def _serialize_response_format(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    return value


def _has_meaningful_structured_response(value: Any, *, key: str | None) -> bool:
    if value is None:
        return False
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if not isinstance(value, dict):
        return True
    if value:
        if key and set(value.keys()) == {key}:
            return bool(value.get(key))
        return True
    return False


async def _maybe_extract_structured_response_from_messages(
    *,
    agent_registration: Any,
    request_payload: Any,
    messages: Any,
    structured_response: Any,
) -> Any:
    response_format = getattr(request_payload, "response_format", None)
    if response_format is None:
        return structured_response
    if _has_meaningful_structured_response(
        structured_response,
        key=getattr(agent_registration, "structured_response_key", None),
    ):
        return structured_response
    if not isinstance(messages, list):
        return structured_response
    content = extract_final_reply_text(messages)
    if not content:
        return structured_response
    extracted = await extract_structured_output_from_content(
        content=content,
        response_format=response_format,
        llm_model=getattr(request_payload, "llm_model", None),
        user_id=getattr(request_payload, "user_id", None),
        workspace_id=getattr(request_payload, "workspace_id", None),
        conversation_id=getattr(request_payload, "conversation_id", None)
        or getattr(request_payload, "thread_id", None),
        request_id=getattr(request_payload, "request_id", None),
        agent_id=getattr(agent_registration, "agent_id", None),
    )
    structured_response_key = getattr(
        agent_registration,
        "structured_response_key",
        None,
    )
    if structured_response_key:
        return {structured_response_key: extracted}
    return extracted


def _should_persist_invoke_request(
    thread_id: str | None,
    request_payload: Any,
) -> bool:
    if not thread_id:
        return False
    # System background runs (schedules, pipelines) never create user-visible
    # conversations; their trace lives in schedule_runs instead.
    from services.jobs.system_user import is_system_user

    if is_system_user(getattr(request_payload, "user_id", None)):
        return False
    return getattr(request_payload, "kind", None) != "background_trigger"


def _ensure_invoke_persistence(
    *,
    agent_id: str,
    request_payload: Any,
    conversation_id: str,
    request_id: str,
    hide_from_conversation_list: bool = False,
) -> None:
    db = SessionLocal()
    try:
        conversation = (
            db.query(Conversations)
            .filter(Conversations.conversation_id == conversation_id)
            .first()
        )
        if conversation is None:
            conversation_meta = {"agent_id": agent_id}
            if hide_from_conversation_list:
                conversation_meta[HIDE_FROM_CONVERSATION_LIST_META_KEY] = True
            conversation = Conversations(
                conversation_id=conversation_id,
                workspace_id=request_payload.workspace_id,
                title=None,
                meta=conversation_meta,
            )
            db.add(conversation)
        else:
            if request_payload.workspace_id and not conversation.workspace_id:
                conversation.workspace_id = request_payload.workspace_id
            conversation_meta = dict(conversation.meta or {})
            if conversation_meta.get("agent_id") != agent_id:
                conversation_meta["agent_id"] = agent_id
            if hide_from_conversation_list:
                conversation_meta[HIDE_FROM_CONVERSATION_LIST_META_KEY] = True
            if conversation.meta != conversation_meta:
                conversation.meta = conversation_meta

        existing_request = (
            db.query(MessageRequests)
            .filter(MessageRequests.request_id == request_id)
            .first()
        )
        if existing_request is None:
            user_message = _extract_user_message(request_payload)
            db.add(
                MessageRequests(
                    request_id=request_id,
                    conversation_id=conversation_id,
                    workspace_id=request_payload.workspace_id,
                    user_message=user_message or f"Invoke {agent_id}",
                    status=MessageRequestStatus.PENDING,
                    meta={
                        "agent_id": agent_id,
                        "user_id": request_payload.user_id,
                        "customer_id": request_payload.customer_id,
                        "schema_name": request_payload.schema_name,
                        "kind": request_payload.kind,
                        "resume": request_payload.resume,
                        "resume_values": request_payload.resume_values,
                        "resume_message": request_payload.resume_message,
                        "autonomy": request_payload.autonomy,
                        "enc_token": request_payload.enc_token,
                        "llm_model": request_payload.llm_model,
                        "user_email": request_payload.user_email,
                        "response_format": _serialize_response_format(
                            getattr(request_payload, "response_format", None)
                        ),
                    },
                )
            )
            if user_message and not getattr(request_payload, "resume", None):
                # Flush the parent request row before inserting the child message row
                # so the FK to message_requests is always satisfied.
                db.flush()
                db.add(
                    ConversationMessages(
                        message_id=str(uuid4()),
                        conversation_id=conversation_id,
                        request_id=request_id,
                        type="message",
                        role="user",
                        content=user_message,
                        is_hidden=False,
                        meta=(
                            {"user_id": request_payload.user_id}
                            if request_payload.user_id
                            else {}
                        ),
                    )
                )

        db.commit()
    except Exception:
        db.rollback()
        logger.exception(
            "Failed to create persistence rows for direct agent invoke %s",
            agent_id,
        )
        raise
    finally:
        db.close()


def _finalize_invoke_request(
    request_id: str,
    *,
    conversation_id: str,
    success: bool,
    error_message: str | None = None,
) -> None:
    db = SessionLocal()
    try:
        db.query(MessageRequests).filter(
            MessageRequests.request_id == request_id
        ).update(
            {
                "status": (
                    MessageRequestStatus.COMPLETED
                    if success
                    else MessageRequestStatus.FAILED
                ),
                "error_message": None if success else error_message,
                "updated_at": datetime.now(),
            }
        )
        if success:
            db.query(Conversations).filter(
                Conversations.conversation_id == conversation_id
            ).update(
                {
                    "has_unread_response": True,
                    "updated_at": datetime.now(),
                }
            )
        db.commit()
    finally:
        db.close()


async def invoke_registered_agent(
    agent_id: str,
    data: dict[str, Any],
    *,
    background: bool = False,
    allow_background_override: bool = False,
) -> AgentInvocationResult:
    conversation_id = (
        data.get("conversation_id")
        or data.get("thread_id")
        or (None if background else str(uuid4()))
    )
    agent_registration, request_payload = validate_and_normalize_agent_request(
        agent_id, data
    )
    if (
        background
        and not allow_background_override
        and not agent_registration.allow_background_run
    ):
        raise ValueError(
            f"Agent '{agent_id}' is not enabled for background jobs"
        )

    thread_id = build_invocation_thread_id(
        agent_id,
        conversation_id,
        background=background,
    )
    request_id = str(uuid4())
    assert_user_has_credit(getattr(request_payload, "user_id", None))
    should_persist_request = _should_persist_invoke_request(
        thread_id,
        request_payload,
    )
    hide_from_conversation_list = bool(
        getattr(request_payload, "kind", None) != "automation"
        and bool((getattr(agent_registration, "meta", None) or {}).get(HIDE_FROM_CONVERSATION_LIST_META_KEY))
    )

    if should_persist_request:
        _ensure_invoke_persistence(
            agent_id=agent_id,
            request_payload=request_payload,
            conversation_id=thread_id,
            request_id=request_id,
            hide_from_conversation_list=hide_from_conversation_list,
        )

    from endpoints.agents import process_completion_internal

    try:
        messages, _, structured_response = await process_completion_internal(
            request_payload,
            conversation_id=thread_id,
            request_id_param=request_id,
        )
    except Exception:
        if should_persist_request:
            _finalize_invoke_request(
                request_id,
                conversation_id=thread_id,
                success=False,
                error_message="Direct agent invoke crashed before completion",
            )
        raise

    structured_response = await _maybe_extract_structured_response_from_messages(
        agent_registration=agent_registration,
        request_payload=request_payload,
        messages=messages,
        structured_response=structured_response,
    )
    if should_persist_request:
        _finalize_invoke_request(
            request_id,
            conversation_id=thread_id,
            success=isinstance(messages, list),
            error_message=(
                None if isinstance(messages, list) else str(messages)
            ),
        )
    return AgentInvocationResult(
        agent_id=agent_id,
        request_payload=request_payload,
        messages=messages,
        structured_response=structured_response,
    )


__all__ = [
    "AgentInvocationResult",
    "ValidationError",
    "_should_persist_invoke_request",
    "build_invocation_thread_id",
    "invoke_registered_agent",
    "validate_and_normalize_agent_request",
]
