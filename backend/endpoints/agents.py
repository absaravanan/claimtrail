import asyncio
from contextlib import nullcontext
from dataclasses import dataclass, field
import inspect
import json
import logging
import os
import uuid
from typing import Dict, Any
import time
from fastapi import Depends, HTTPException, Request, Query

from fastapi import APIRouter
from typing import Optional

from utils.messages import extract_text_content
from sqlalchemy.orm import Session
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, AIMessageChunk, ToolMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.errors import GraphRecursionError
from langfuse import get_client
from endpoints.schemas import StreamState
from endpoints.schemas import SuccessResponse
from langchain_core.load import dumps as langgraph_dumps
from langfuse.langchain import CallbackHandler
from langchain_core.runnables import RunnableConfig
from pydantic import ValidationError
from settings import (
    DATABASE_URL,
    DEFAULT_AGENT_MODEL,
    DEFAULT_RECURSION_LIMIT,
    LANGFUSE_TRACING_ENABLED,
    RATE_LIMIT_AGENT_INVOKE,
)
from utils.rate_limit import limiter, user_key_func
from cruds.db import (
    ConversationMessages,
    Conversations,
    SessionLocal,
    get_db,
)
from endpoints.schemas import (
    ConversationRequest,
    ChatCompletionResponse,
    ChatCompletionStreamResponse,
    ChatCompletionChoice,
    ChatCompletionStreamChoice,
    ChatMessage,
    MessageRole,
    ChatCompletionUsage,
    PromptTokensDetails,
    CompletionTokensDetails,
)
from endpoints.schemas import ConversationRetrieveInput
from agents.admin_metadata import (
    AdminAgentInventoryPayload,
    build_admin_agent_inventory,
)
from agents.registry import get_registered_agent, list_registered_agents
from cruds.utils import get_connection_pool
from services.sse_manager import sse_manager
from services.resume_utils import build_resume_command
from services.agent_invocation import invoke_registered_agent
from services.agent_jobs import dispatch_trigger_event
from services.agent_triggers import TriggerEvent
from services.guardrails import (
    GuardrailDecision,
    default_override_message,
    evaluate_output_text,
    is_internal_context_artifact,
    streaming_guardrails_enabled,
    streaming_guardrails_poll_interval_seconds,
)
from services.memory_manager import save_agent_trace
from services.token_credits import (
    RequestInputTooLargeError,
    TokenCreditExceededError,
    assert_input_within_request_cap,
    assert_user_has_credit,
    summarize_request_usage,
    token_credit_callback,
)
from services.skills import resolve_agent_skill_definitions
from endpoints.schemas import ContextSchema
from langchain_core.globals import set_debug
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    require_permission,
    resolve_effective_user_id,
)

# LangChain/LangGraph debug logging is very noisy and can add CPU overhead.
set_debug(os.getenv("LANGCHAIN_DEBUG", "").lower() == "true")
router = APIRouter()
logger = logging.getLogger(__name__)

langfuse_client = get_client() if LANGFUSE_TRACING_ENABLED else None


def _langfuse_callbacks() -> list[CallbackHandler]:
    if not LANGFUSE_TRACING_ENABLED:
        return []
    return [CallbackHandler()]


def _quota_exceeded_http_exception(exc: TokenCreditExceededError) -> HTTPException:
    return HTTPException(status_code=402, detail=str(exc))


def _langfuse_span(name: str):
    if not LANGFUSE_TRACING_ENABLED or langfuse_client is None:
        return nullcontext(None)
    return langfuse_client.start_as_current_span(name=name)


def count_tokens(text: str) -> int:
    """Simple token counting - approximate 1 token per 4 characters"""
    return max(1, len(text) // 4)


def calculate_usage(messages: list, completion_content: str) -> ChatCompletionUsage:
    """Calculate token usage for the response"""
    prompt_tokens = sum(count_tokens(msg.content) for msg in messages)
    completion_tokens = count_tokens(completion_content)
    total_tokens = prompt_tokens + completion_tokens

    return ChatCompletionUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        prompt_tokens_details=PromptTokensDetails(cached_tokens=0, audio_tokens=0),
        completion_tokens_details=CompletionTokensDetails(
            reasoning_tokens=0,
            audio_tokens=0,
            accepted_prediction_tokens=0,
            rejected_prediction_tokens=0,
        ),
    )


def _agent_metadata(agent_payload: Dict[str, Any]) -> Dict[str, Any]:
    meta = agent_payload.get("meta")
    return meta if isinstance(meta, dict) else {}


def _can_access_agent_payload(
    agent_payload: Dict[str, Any],
    current_user: APIAuthenticatedUser,
) -> bool:
    if current_user.is_admin:
        return True
    meta = _agent_metadata(agent_payload)
    return not any(
        bool(meta.get(flag))
        for flag in ("admin_only", "internal_only", "restricted")
    )


def _ensure_agent_access(agent_id: str, current_user: APIAuthenticatedUser) -> None:
    if current_user.is_admin:
        return
    agent_registration = get_registered_agent(agent_id)
    meta = dict(agent_registration.meta or {})
    if any(bool(meta.get(flag)) for flag in ("admin_only", "internal_only", "restricted")):
        raise HTTPException(
            status_code=403,
            detail="Not authorized to invoke this agent.",
        )


async def _build_registered_agent(
    agent_registration,
    data: ConversationRequest,
    checkpointer,
    skill_definitions=None,
    default_skill_ids=None,
    request_id: str | None = None,
    conversation_id: str | None = None,
):
    compiled_graph = agent_registration.factory(
        user_id=data.user_id,
        workspace_id=data.workspace_id,
        checkpointer=checkpointer,
        llm_model=data.llm_model,
        skill_definitions=skill_definitions,
        default_skill_ids=default_skill_ids,
        request_id=request_id,
        conversation_id=conversation_id,
        autonomy=data.autonomy,
    )
    if inspect.isawaitable(compiled_graph):
        compiled_graph = await compiled_graph
    return compiled_graph


def _conversation_agent_id(db: Session, conversation_id: str | None) -> str:
    if not conversation_id:
        return "supervisor"

    conversation = (
        db.query(Conversations)
        .filter(Conversations.conversation_id == conversation_id)
        .first()
    )
    if not conversation:
        return "supervisor"

    meta = conversation.meta or {}
    return meta.get("agent_id") or "supervisor"


def _extract_structured_response_from_stream_state(state: Any) -> Any:
    if isinstance(state, dict):
        if "structured_response" in state:
            return state["structured_response"]
        for value in state.values():
            if isinstance(value, dict) and "structured_response" in value:
                return value["structured_response"]
    return None


def _coerce_structured_payload(value: Any) -> Dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return value
    return {}


def _extract_sub_agent_namespace_from_reasoning_content(content: Any) -> Optional[str]:
    if not isinstance(content, str):
        return None
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or payload.get("event") != "sub_agent":
        return None
    namespace = payload.get("agent_name") or payload.get("id")
    return namespace if isinstance(namespace, str) and namespace else None


def _load_last_persisted_sub_agent_namespace(
    conversation_id: Optional[str],
) -> Optional[str]:
    if not conversation_id:
        return None

    db = SessionLocal()
    try:
        messages = (
            db.query(ConversationMessages)
            .filter(
                ConversationMessages.conversation_id == conversation_id,
                ConversationMessages.type == "reasoning",
                ConversationMessages.role == MessageRole.assistant.value,
            )
            .order_by(ConversationMessages.created_at.desc())
            .limit(50)
            .all()
        )
        for message in messages:
            namespace = _extract_sub_agent_namespace_from_reasoning_content(
                getattr(message, "content", None)
            )
            if namespace:
                return namespace
        return None
    finally:
        db.close()

async def save_message_to_db(message: Dict[str, Any], conversation_id: str, request_id: str, message_id: str) -> bool:
    """Save a single message to the database immediately
    
    Args:
        message: Message dict with type, role, content, additional_kwargs
        conversation_id: Conversation ID
        request_id: Request ID
        message_id: Pre-generated message ID to use
        
    Returns:
        True if saved successfully, False if failed
    """
    db = SessionLocal()
    try:
        message_type = message.get('type', 'message')
        
        message_record = ConversationMessages(
            message_id=message_id,
            conversation_id=conversation_id,
            request_id=request_id,
            type=message_type,
            role=message['role'],
            content=message['content'],
            additional_kwargs=message.get('additional_kwargs')
        )
        db.add(message_record)
        db.commit()
        
        logger.debug(f"[Database-Realtime] Saved message type='{message_type}', id={message_id}, content_length={len(message['content'])}")
        return True
    except Exception as e:
        db.rollback()
        logger.error(f"[Database-Realtime] Failed to save message in real-time: {e}")
        return False
    finally:
        db.close()


@dataclass
class _ProcessCompletionState:
    final_messages: list[Dict[str, Any]] = field(default_factory=list)
    saved_message_ids: set[str] = field(default_factory=set)
    last_sent_content: str = ""
    last_sent_reasoning: str = ""
    last_sent_additional_kwargs: Any = None
    processing_complete_sent: bool = False
    latest_structured_response: Any = None
    accumulated_response_tokens: str = ""
    trace_events: list[Dict[str, Any]] = field(default_factory=list)
    error_message: str | None = None
    active_sub_agent_namespace: str | None = None
    guardrail_blocked: bool = False
    guardrail_override_sent: bool = False
    guardrail_decision: GuardrailDecision | None = None
    guardrail_last_checked_length: int = 0
    guardrail_output_text: str = ""
    guardrail_monitor_finished: bool = False
    guardrail_monitor_task: asyncio.Task | None = None


def _record_trace_event(
    state: _ProcessCompletionState,
    *,
    event_type: str,
    agent_name: str | None = None,
    node_name: str | None = None,
    namespace: str | None = None,
    content: str | None = None,
    message_type: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    event = {
        "event_type": event_type,
        "agent_name": agent_name,
        "node_name": node_name,
        "namespace": namespace,
        "content": content,
        "message_type": message_type,
    }
    if extra:
        event["extra"] = extra
    state.trace_events.append(event)


def _build_langchain_messages(data: ConversationRequest) -> list:
    messages = []
    for msg in data.messages:
        normalized_content = extract_text_content(msg.content)
        if msg.role == MessageRole.system:
            messages.append(SystemMessage(content=normalized_content))
        elif msg.role == MessageRole.user:
            messages.append(HumanMessage(content=normalized_content))
        elif msg.role == MessageRole.assistant:
            messages.append(AIMessage(content=normalized_content))
    return messages


def _build_stream_state(
    data: ConversationRequest,
    messages: list,
    conversation_id: Optional[str],
) -> StreamState:
    return StreamState(
        messages=messages,
        question=messages[-1],
        workspace_id=data.workspace_id,
        customer_id=data.customer_id,
        user_id=data.user_id,
        thread_id=conversation_id,
        schema_name=data.schema_name,
        kind=data.kind,
        recursion_count=0,
        ui=[],
    )


def _build_stream_context(
    data: ConversationRequest,
    request_id: str,
    conversation_id: Optional[str],
    current_agent_id: str,
    current_agent_meta=None,
    skill_definitions=None,
    default_skill_ids=None,
) -> ContextSchema:
    return ContextSchema(
        user_id=data.user_id,
        workspace_id=data.workspace_id,
        user_email=data.user_email,
        request_id=request_id,
        conversation_id=conversation_id,
        autonomy=data.autonomy,
        enc_token=data.enc_token,
        current_agent_id=current_agent_id,
        current_agent_meta=dict(current_agent_meta or {}),
        skill_definitions=skill_definitions or [],
        default_skill_ids=default_skill_ids or [],
    )


async def _build_stream_generator(
    compiled_graph,
    data: ConversationRequest,
    stream_state: StreamState,
    config: RunnableConfig,
    request_id: str,
    conversation_id: Optional[str],
    current_agent_id: str,
    current_agent_meta=None,
    skill_definitions=None,
    default_skill_ids=None,
):
    context = _build_stream_context(
        data,
        request_id,
        conversation_id,
        current_agent_id,
        current_agent_meta,
        skill_definitions,
        default_skill_ids,
    )
    logger.debug(
        f"[Graph] Resume flag: {data.resume}, Resume values: {data.resume_values}"
    )

    if data.resume or data.resume_values:
        resume_payload = data.resume_values

        resume_command = build_resume_command(
            resume_payload,
            data.resume_message or extract_text_content(data.messages[-1].content),
        )
        return compiled_graph.astream(
            resume_command,
            stream_mode=["updates", "custom", "messages"],
            config=config,
            subgraphs=True,
            context=context,
        )

    return compiled_graph.astream(
        stream_state,
        stream_mode=["updates", "custom", "messages"],
        config=config,
        subgraphs=True,
        context=context,
    )


def _normalize_stream_chunk(chunk):
    # With subgraphs=True and multiple stream_modes, chunks come as 3-tuples:
    # (namespace, stream_mode, data)
    # Example: ((), 'updates', {'__interrupt__': ...})
    # Example: (('agent:abc123',), 'custom', 'Polling job status...')
    stream_mode_type = None
    namespace = None
    sub_agent_namespace = None
    state = chunk

    def _set_namespaces(namespace_tuple: tuple[Any, ...]) -> None:
        nonlocal namespace, sub_agent_namespace
        if len(namespace_tuple) == 0:
            return
        namespace = _get_primary_namespace(namespace_tuple)
        sub_agent_namespace = _resolve_sub_agent_namespace(namespace_tuple)

    if isinstance(chunk, tuple) and len(chunk) == 3:
        namespace_tuple, mode, data = chunk
        stream_mode_type = mode
        state = data
        if isinstance(namespace_tuple, tuple):
            _set_namespaces(namespace_tuple)
    elif isinstance(chunk, tuple) and len(chunk) == 2:
        first_elem, second_elem = chunk
        if isinstance(first_elem, str) and first_elem in [
            "updates",
            "custom",
            "values",
            "messages",
            "debug",
        ]:
            stream_mode_type = first_elem
            state = second_elem
        elif isinstance(first_elem, tuple):
            namespace_tuple = first_elem
            state = second_elem
            _set_namespaces(namespace_tuple)

    return stream_mode_type, namespace, sub_agent_namespace, state


def _strip_namespace_identifier(segment: Any) -> Optional[str]:
    if not isinstance(segment, str):
        return None
    return segment.split(":", 1)[0]


def _get_primary_namespace(namespace_tuple: tuple[Any, ...]) -> Optional[str]:
    if len(namespace_tuple) == 0:
        return None
    return _strip_namespace_identifier(namespace_tuple[0])


def _resolve_sub_agent_namespace(namespace_tuple: tuple[Any, ...]) -> Optional[str]:
    resolved_segments = [
        stripped
        for segment in namespace_tuple
        if (stripped := _strip_namespace_identifier(segment)) and stripped.endswith("_agent")
    ]
    if not resolved_segments:
        return None
    return resolved_segments[-1]


def _resolve_sub_agent_display_name(namespace: str) -> str:
    try:
        registered_agent = get_registered_agent(namespace)
    except ValueError:
        return namespace
    return registered_agent.display_name or namespace


def _format_sub_agent_label(agent_name: str) -> str:
    normalized = agent_name.strip()
    if not normalized:
        normalized = "sub-agent"
    return f"Using {normalized.title()}..."


def _build_sub_agent_reasoning_event(namespace: str) -> str:
    display_name = _resolve_sub_agent_display_name(namespace)
    return json.dumps(
        {
            "event": "sub_agent",
            "id": namespace,
            "label": _format_sub_agent_label(display_name),
            "agent_name": namespace,
            "display_name": display_name,
        }
    )


def _extract_node_update(state: Any) -> tuple[Optional[str], Optional[dict]]:
    if state and isinstance(state, dict):
        for node_name, node_data in state.items():
            if node_name not in ["__interrupt__"] and isinstance(node_data, dict):
                return node_name, node_data
    return None, None


def _log_tool_calls(tool_calls: Any) -> None:
    if not tool_calls:
        return

    for tool_call in tool_calls:
        if isinstance(tool_call, dict):
            tool_name = tool_call.get("name") or tool_call.get("function", {}).get("name")
            tool_args = tool_call.get("args") or tool_call.get("function", {}).get(
                "arguments"
            )
        else:
            tool_name = getattr(tool_call, "name", None)
            tool_args = getattr(tool_call, "args", {})
        logger.debug(f"Tool call: {tool_name}, payload: {tool_args}")


def _extract_tool_calls_info(latest_message: Any, additional_kwargs: Any) -> tuple[str, Any]:
    tool_calls_info = ""
    tool_calls = getattr(latest_message, "tool_calls", None) or additional_kwargs.get(
        "tool_calls", []
    )

    if tool_calls:
        tool_calls_parts = []
        for tool_call in tool_calls:
            if isinstance(tool_call, dict):
                func_name = tool_call.get("function", {}).get("name") or tool_call.get(
                    "name"
                )
                func_args = tool_call.get("function", {}).get("arguments") or tool_call.get(
                    "args", {}
                )
            else:
                func_name = getattr(tool_call, "name", None)
                func_args = getattr(tool_call, "args", {})

            if func_name:
                if isinstance(func_args, str):
                    args_str = func_args
                else:
                    args_str = json.dumps(func_args, indent=2)
                # Tool-call formatting is intentionally left disabled to preserve
                # the current externally visible reasoning output behavior.
                _ = args_str

        if tool_calls_parts:
            tool_calls_info = "\n".join(tool_calls_parts)

    return tool_calls_info, tool_calls


def _extract_unsent_content(full_content: str, last_sent_content: str) -> str:
    if full_content.startswith(last_sent_content):
        return full_content[len(last_sent_content) :]
    return full_content


def _is_internal_context_artifact(content: str) -> bool:
    return is_internal_context_artifact(content)


def _should_suppress_visible_message(*, role: str, message_type: str, content: str) -> bool:
    if role != MessageRole.assistant.value:
        return False
    if message_type not in {"message", "reasoning"}:
        return False
    return _is_internal_context_artifact(content)


def _guardrail_extra(decision: GuardrailDecision | None) -> dict[str, Any]:
    if decision is None:
        return {}
    return {
        "action": decision.action,
        "category": decision.category,
        "policy_id": decision.policy_id,
        "matched_text": decision.matched_text,
    }


async def _send_guardrail_event(
    *,
    event_type: str,
    conversation_id: Optional[str],
    request_id: str,
    decision: GuardrailDecision | None = None,
) -> None:
    if not conversation_id:
        return

    payload = {
        "type": event_type,
        "conversation_id": conversation_id,
        "request_id": request_id,
    }
    payload.update(
        {
            key: value
            for key, value in _guardrail_extra(decision).items()
            if value is not None
        }
    )
    await sse_manager.send_to_conversation(conversation_id, payload)


async def _emit_guardrail_override_message(
    state: _ProcessCompletionState,
    *,
    conversation_id: Optional[str],
    request_id: str,
    decision: GuardrailDecision | None,
) -> None:
    if state.guardrail_override_sent:
        return

    state.guardrail_override_sent = True
    override_text = (
        (decision.override_text if decision is not None else None)
        or default_override_message()
    ).strip()
    state.accumulated_response_tokens = ""
    state.last_sent_content = override_text
    state.last_sent_additional_kwargs = None

    _record_trace_event(
        state,
        event_type="guardrail_override_sent",
        node_name="guardrail",
        content=override_text,
        message_type="message",
        extra=_guardrail_extra(decision),
    )
    await _append_emit_and_save_message(
        state,
        message_type="message",
        conversation_id=conversation_id,
        request_id=request_id,
        message_id=str(uuid.uuid4()),
        role=MessageRole.assistant.value,
        content=override_text,
        additional_kwargs={
            "guardrail_override": True,
            **_guardrail_extra(decision),
        },
    )


async def _activate_guardrail_block(
    state: _ProcessCompletionState,
    *,
    conversation_id: Optional[str],
    request_id: str,
    decision: GuardrailDecision,
    source: str,
) -> bool:
    if state.guardrail_blocked:
        return False

    state.guardrail_blocked = True
    state.guardrail_decision = decision
    _record_trace_event(
        state,
        event_type="guardrail_blocked",
        node_name="guardrail",
        content=decision.matched_text,
        message_type="guardrail",
        extra={"source": source, **_guardrail_extra(decision)},
    )
    await _send_guardrail_event(
        event_type="guardrail_blocked",
        conversation_id=conversation_id,
        request_id=request_id,
        decision=decision,
    )
    await _emit_guardrail_override_message(
        state,
        conversation_id=conversation_id,
        request_id=request_id,
        decision=decision,
    )
    return True


async def _run_streaming_guardrail_monitor(
    state: _ProcessCompletionState,
    *,
    conversation_id: Optional[str],
    request_id: str,
) -> None:
    try:
        while not state.guardrail_monitor_finished and not state.guardrail_blocked:
            current_output = state.guardrail_output_text
            if len(current_output) > state.guardrail_last_checked_length:
                state.guardrail_last_checked_length = len(current_output)
                decision = evaluate_output_text(current_output)
                if decision.is_blocked:
                    await _activate_guardrail_block(
                        state,
                        conversation_id=conversation_id,
                        request_id=request_id,
                        decision=decision,
                        source="stream_monitor",
                    )
                    return
            await asyncio.sleep(streaming_guardrails_poll_interval_seconds())
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning(
            "Streaming guardrail monitor failed for request %s: %s",
            request_id,
            exc,
        )


async def _append_emit_and_save_message(
    state: _ProcessCompletionState,
    *,
    message_type: str,
    conversation_id: Optional[str],
    request_id: Optional[str],
    message_id: str,
    role: str,
    content: str,
    additional_kwargs: Any,
    sleep_for: Optional[float] = None,
) -> Dict[str, Any]:
    message_db_id = str(uuid.uuid4())
    message = {
        "type": message_type,
        "conversation_id": conversation_id,
        "request_id": request_id,
        "id": message_id,
        "message_db_id": message_db_id,
        "role": role,
        "content": content,
        "additional_kwargs": additional_kwargs,
    }
    state.final_messages.append(message)

    if conversation_id:
        await sse_manager.send_to_conversation(conversation_id, message)

    if conversation_id and request_id:
        success = await save_message_to_db(
            message, conversation_id, request_id, message_db_id
        )
        if success:
            state.saved_message_ids.add(message_db_id)

    if sleep_for:
        await asyncio.sleep(sleep_for)

    return message


async def _send_processing_complete(
    conversation_id: Optional[str],
    request_id: str,
    *,
    failsafe: bool,
) -> bool:
    if not conversation_id:
        if not failsafe:
            logger.warning(
                "[SSE-Graph] conversation_id is None, NOT sending processing_complete"
            )
        return False

    try:
        if failsafe:
            logger.warning(
                "[SSE-Graph-FINALLY] processing_complete was NOT sent during normal flow, sending as failsafe for %s",
                conversation_id,
            )
        else:
            logger.debug(
                f"[SSE-Graph] Sending processing_complete for {conversation_id}"
            )

        sent_count = await sse_manager.send_to_conversation(
            conversation_id,
            {
                "type": "processing_complete",
                "conversation_id": conversation_id,
                "request_id": request_id,
            },
        )

        if failsafe:
            logger.debug(
                f"[SSE-Graph-FINALLY] processing_complete sent to {sent_count} connections"
            )
            await asyncio.sleep(0.1)
        else:
            logger.debug(
                f"[SSE-Graph] processing_complete sent to {sent_count} local connections"
            )
            await asyncio.sleep(0.2)

        return True
    except Exception as e:
        if failsafe:
            logger.error(
                f"[SSE-Graph-FINALLY] ERROR sending processing_complete in finally block: {e}"
            )
        else:
            logger.error(
                f"[SSE-Graph] ERROR sending processing_complete: {e}", exc_info=True
            )
        return False


async def _raise_if_request_cancelled(request_id: str) -> None:
    from services.message_queue import (
        RequestCancelledError,
        message_queue_service,
    )

    if await message_queue_service.is_request_cancelled(request_id):
        raise RequestCancelledError(f"Request {request_id} was cancelled")


async def _handle_message_stream_chunk(
    state: _ProcessCompletionState,
    stream_state: Any,
    namespace: Optional[str],
    conversation_id: Optional[str],
    request_id: str,
) -> bool:
    if not (isinstance(stream_state, tuple) and len(stream_state) == 2):
        return True

    message_chunk, _metadata = stream_state
    if not isinstance(message_chunk, (AIMessage, AIMessageChunk)):
        return True

    if namespace is not None and namespace != "":
        return True

    chunk_content = getattr(message_chunk, "content", "")
    has_tool_call_chunks = bool(getattr(message_chunk, "tool_call_chunks", None))
    if (
        chunk_content
        and isinstance(chunk_content, str)
        and not has_tool_call_chunks
        and conversation_id
    ):
        state.accumulated_response_tokens += chunk_content
        if streaming_guardrails_enabled():
            state.guardrail_output_text += chunk_content
            if state.guardrail_blocked:
                return True
        token_event = {
            "type": "stream_token",
            "conversation_id": conversation_id,
            "request_id": request_id,
            "content": chunk_content,
        }
        await sse_manager.send_to_conversation(conversation_id, token_event)

    return True


async def _handle_custom_stream_chunk(
    state: _ProcessCompletionState,
    stream_state: Any,
    conversation_id: Optional[str],
    request_id: str,
) -> bool:
    if not (conversation_id and stream_state):
        return True

    content = str(stream_state) if not isinstance(stream_state, str) else stream_state
    if _should_suppress_visible_message(
        role=MessageRole.assistant.value,
        message_type="reasoning",
        content=content,
    ):
        logger.warning(
            "[SSE] Suppressing leaked internal reasoning artifact for request %s",
            request_id,
        )
        return True
    event_type = "custom"
    parsed_event = None
    if isinstance(content, str):
        try:
            parsed_event = json.loads(content)
        except json.JSONDecodeError:
            parsed_event = None

    if isinstance(parsed_event, dict) and parsed_event.get("event") == "sub_agent":
        namespace = parsed_event.get("agent_name") or parsed_event.get("id")
        if namespace and state.active_sub_agent_namespace == namespace:
            return True
        if namespace:
            state.active_sub_agent_namespace = namespace
        event_type = "sub_agent"

    _record_trace_event(
        state,
        event_type=event_type,
        agent_name=(
            state.active_sub_agent_namespace if event_type == "sub_agent" else None
        ),
        namespace=(
            state.active_sub_agent_namespace if event_type == "sub_agent" else None
        ),
        content=content,
        message_type="reasoning",
    )
    reasoning_message = await _append_emit_and_save_message(
        state,
        message_type="reasoning",
        conversation_id=conversation_id,
        request_id=request_id,
        message_id=str(uuid.uuid4()),
        role=MessageRole.assistant.value,
        content=content,
        additional_kwargs=None,
        sleep_for=0.05,
    )
    logger.debug(
        f"[SSE] Added tool reasoning message to final_messages (total: {len(state.final_messages)})"
    )
    logger.debug(
        f"[Database-Realtime] Saved tool reasoning message {reasoning_message['message_db_id']}"
    )
    return True


async def _emit_sub_agent_transition(
    state: _ProcessCompletionState,
    *,
    namespace: Optional[str],
    conversation_id: Optional[str],
    request_id: str,
) -> None:
    if not namespace:
        return

    if state.active_sub_agent_namespace == namespace:
        return

    state.active_sub_agent_namespace = namespace
    content = _build_sub_agent_reasoning_event(namespace)
    _record_trace_event(
        state,
        event_type="sub_agent",
        agent_name=namespace,
        namespace=namespace,
        content=content,
        message_type="reasoning",
    )
    await _append_emit_and_save_message(
        state,
        message_type="reasoning",
        conversation_id=conversation_id,
        request_id=request_id,
        message_id=str(uuid.uuid4()),
        role=MessageRole.assistant.value,
        content=content,
        additional_kwargs=None,
    )


async def _handle_interrupts(
    state: _ProcessCompletionState,
    stream_state: Any,
    conversation_id: Optional[str],
    request_id: str,
) -> bool:
    if not (stream_state and "__interrupt__" in stream_state):
        return False

    interrupts = stream_state["__interrupt__"]
    logger.debug(f"Interrupt detected: {len(interrupts)} interrupt(s)")
    emitted_interrupt = False

    for index, interrupt in enumerate(interrupts):
        interrupt_value = interrupt.value
        logger.debug(f"Interrupt #{index}: {interrupt_value}")

        if isinstance(interrupt_value, dict):
            additional_kwargs = interrupt_value.get("additional_kwargs")
            ui_components = (
                additional_kwargs.get("ui_components")
                if isinstance(additional_kwargs, dict)
                else None
            )
            ui_props = (
                ui_components.get("props") if isinstance(ui_components, dict) else None
            )
            interrupt_request_id = (
                ui_props.get("request_id") if isinstance(ui_props, dict) else None
            )
            interrupt_session_id = (
                ui_props.get("session_id") if isinstance(ui_props, dict) else None
            )
            interrupt_type = interrupt_value.get("type", "message")
            interrupt_role = interrupt_value.get("role", MessageRole.assistant.value)
            interrupt_content = interrupt_value.get("content", "")
            if _should_suppress_visible_message(
                role=interrupt_role,
                message_type=interrupt_type,
                content=interrupt_content,
            ):
                logger.warning(
                    "[SSE] Suppressing leaked interrupt artifact for request %s",
                    request_id,
                )
                continue
            _record_trace_event(
                state,
                event_type="interrupt",
                content=interrupt_content,
                message_type=interrupt_type,
                extra={
                    "role": interrupt_role,
                    "additional_kwargs": interrupt_value.get("additional_kwargs"),
                },
            )
            interrupt_message = await _append_emit_and_save_message(
                state,
                message_type=interrupt_type,
                conversation_id=conversation_id,
                request_id=request_id,
                message_id=str(uuid.uuid4()),
                role=interrupt_role,
                content=interrupt_content,
                additional_kwargs=interrupt_value.get("additional_kwargs"),
                sleep_for=0.05 if conversation_id else None,
            )
            logger.debug(
                f"[SSE] Added interrupt message to final_messages (total: {len(state.final_messages)})"
            )
            if conversation_id:
                logger.debug(
                    f"[SSE] Sending interrupt message (type: {interrupt_message['type']}, content_length: {len(interrupt_message['content'])})"
                )
                if interrupt_message["message_db_id"] in state.saved_message_ids:
                    logger.debug(
                        f"[Database-Realtime] Saved interrupt message {interrupt_message['message_db_id']}"
                    )
            emitted_interrupt = True

    return emitted_interrupt


async def _handle_tool_call_reasoning(
    state: _ProcessCompletionState,
    latest_message: Any,
    additional_kwargs: Any,
    conversation_id: Optional[str],
    request_id: str,
) -> None:
    if not conversation_id:
        return

    state.accumulated_response_tokens = ""
    tool_calls_info, tool_calls = _extract_tool_calls_info(
        latest_message, additional_kwargs
    )
    full_reasoning = tool_calls_info

    if not full_reasoning or full_reasoning == state.last_sent_reasoning:
        return

    new_reasoning = _extract_unsent_content(full_reasoning, state.last_sent_reasoning)
    if not full_reasoning.startswith(state.last_sent_reasoning):
        state.last_sent_reasoning = ""

    if not new_reasoning:
        return

    state.last_sent_reasoning = full_reasoning
    logger.debug(
        f"[SSE] Sending reasoning chunk (length: {len(new_reasoning)} chars, has_tool_calls: {bool(tool_calls)})"
    )
    _record_trace_event(
        state,
        event_type="tool_reasoning",
        agent_name=getattr(latest_message, "name", None),
        node_name="model",
        content=new_reasoning,
        message_type="reasoning",
        extra={"tool_calls": tool_calls},
    )
    reasoning_message = await _append_emit_and_save_message(
        state,
        message_type="reasoning",
        conversation_id=conversation_id,
        request_id=request_id,
        message_id=latest_message.id,
        role=MessageRole.assistant.value,
        content=new_reasoning,
        additional_kwargs=None,
        sleep_for=0.05,
    )
    logger.debug(
        f"[SSE] Added reasoning message to final_messages (total: {len(state.final_messages)})"
    )
    if reasoning_message["message_db_id"] in state.saved_message_ids:
        logger.debug(
            f"[Database-Realtime] Saved reasoning message {reasoning_message['message_db_id']}"
        )


async def _handle_agent_message(
    state: _ProcessCompletionState,
    latest_message: Any,
    content: str,
    conversation_id: Optional[str],
    request_id: str,
) -> None:
    extracted_content = (state.accumulated_response_tokens or content).strip()
    state.accumulated_response_tokens = ""
    if not extracted_content:
        return

    if streaming_guardrails_enabled() and state.guardrail_blocked:
        if not state.guardrail_override_sent:
            await _emit_guardrail_override_message(
                state,
                conversation_id=conversation_id,
                request_id=request_id,
                decision=state.guardrail_decision,
            )
        return

    if not conversation_id or extracted_content == state.last_sent_content:
        return

    new_content = _extract_unsent_content(
        extracted_content, state.last_sent_content
    )
    if not extracted_content.startswith(state.last_sent_content):
        state.last_sent_content = ""

    if not new_content:
        return

    if streaming_guardrails_enabled():
        final_decision = evaluate_output_text(extracted_content)
        if final_decision.is_blocked:
            await _activate_guardrail_block(
                state,
                conversation_id=conversation_id,
                request_id=request_id,
                decision=final_decision,
                source="final_message",
            )
            return

    if _should_suppress_visible_message(
        role=MessageRole.assistant.value,
        message_type="message",
        content=new_content,
    ):
        logger.warning(
            "[SSE] Suppressing leaked internal assistant artifact for request %s",
            request_id,
        )
        return

    state.last_sent_content = extracted_content
    logger.debug(
        f"[SSE] Sending ai_response chunk (length: {len(new_content)} chars)"
    )
    _record_trace_event(
        state,
        event_type="agent_message",
        agent_name=getattr(latest_message, "name", None),
        node_name="model",
        content=new_content,
        message_type="message",
        extra={"additional_kwargs": state.last_sent_additional_kwargs},
    )
    message = await _append_emit_and_save_message(
        state,
        message_type="message",
        conversation_id=conversation_id,
        request_id=request_id,
        message_id=latest_message.id,
        role=MessageRole.assistant.value,
        content=new_content,
        additional_kwargs=state.last_sent_additional_kwargs,
        sleep_for=0.05,
    )
    state.last_sent_additional_kwargs = None
    logger.debug(
        f"[SSE] Added message to final_messages (total: {len(state.final_messages)})"
    )
    if message["message_db_id"] in state.saved_message_ids:
        logger.debug(f"[Database-Realtime] Saved message {message['message_db_id']}")


async def _handle_update_stream_chunk(
    state: _ProcessCompletionState,
    stream_state: Any,
    conversation_id: Optional[str],
    request_id: str,
    agent_registration,
) -> None:
    update_node_name, node_update = _extract_node_update(stream_state)
    if not (node_update and "messages" in node_update):
        return

    for msg in node_update["messages"]:
        msg_content = extract_text_content(msg.content)
        msg_tc = getattr(msg, "tool_calls", None)

        if isinstance(msg, ToolMessage):
            _record_trace_event(
                state,
                event_type="node_update",
                agent_name=getattr(msg, "name", None),
                node_name=update_node_name,
                content=msg_content[:5000] if msg_content else "",
                message_type="tool_result",
                extra={"tool_call_id": getattr(msg, "tool_call_id", None)},
            )
        elif msg_tc:
            _record_trace_event(
                state,
                event_type="node_update",
                agent_name=getattr(msg, "name", None),
                node_name=update_node_name,
                content=msg_content[:5000] if msg_content else "",
                message_type="tool_call",
                extra={"tool_calls": [
                    {"name": tc.get("name"), "args": tc.get("args")}
                    for tc in msg_tc if isinstance(tc, dict)
                ]},
            )
        else:
            _record_trace_event(
                state,
                event_type="node_update",
                agent_name=getattr(msg, "name", None),
                node_name=update_node_name,
                content=msg_content[:5000] if msg_content else "",
                message_type="message",
            )

    latest_message = node_update["messages"][-1]
    content = extract_text_content(latest_message.content)
    logger.debug(f"content: {content[:200] if content else 'empty'}...")

    msg_tool_calls = getattr(latest_message, "tool_calls", None)
    _log_tool_calls(msg_tool_calls)

    additional_kwargs = latest_message.additional_kwargs
    if additional_kwargs and "ui_components" in additional_kwargs and conversation_id:
        logger.debug(f"[SSE] Found ui_components: {additional_kwargs['ui_components']}")
        state.last_sent_additional_kwargs = additional_kwargs

    is_tool_call_reasoning = update_node_name == "model" and msg_tool_calls
    if is_tool_call_reasoning:
        await _handle_tool_call_reasoning(
            state,
            latest_message,
            additional_kwargs,
            conversation_id,
            request_id,
        )

    is_agent_message = (
        update_node_name == "model"
        and content
        and not msg_tool_calls
        and getattr(latest_message, "name", None) == agent_registration.message_name
    )
    if is_agent_message:
        await _handle_agent_message(
            state,
            latest_message,
            content,
            conversation_id,
            request_id,
        )


async def _append_structured_fallback_message(
    state: _ProcessCompletionState,
    agent_registration,
    conversation_id: Optional[str],
    request_id: str,
) -> None:
    if state.guardrail_blocked:
        return
    if not (
        agent_registration.structured_response_key
        and state.latest_structured_response is not None
        and not any(msg.get("type") == "message" for msg in state.final_messages)
    ):
        return

    normalized_payload = agent_registration.normalize_structured_response(
        state.latest_structured_response
    )
    formatted_content = agent_registration.format_result(normalized_payload)
    if not formatted_content:
        return

    if streaming_guardrails_enabled():
        decision = evaluate_output_text(formatted_content)
        if decision.is_blocked:
            await _activate_guardrail_block(
                state,
                conversation_id=conversation_id,
                request_id=request_id,
                decision=decision,
                source="structured_fallback",
            )
            return

    _record_trace_event(
        state,
        event_type="structured_fallback",
        agent_name=agent_registration.agent_id,
        node_name="structured_fallback",
        content=formatted_content,
        message_type="message",
        extra={"structured_response": normalized_payload},
    )
    await _append_emit_and_save_message(
        state,
        message_type="message",
        conversation_id=conversation_id,
        request_id=request_id,
        message_id=str(uuid.uuid4()),
        role=MessageRole.assistant.value,
        content=formatted_content,
        additional_kwargs={
            "structured_response": normalized_payload,
            "agent_id": agent_registration.agent_id,
        },
    )




# @router.post("/chat/completions")
# async def chat_completions(
#     data: ConversationRequest,
#     db: Session = Depends(get_db),
# ):
#     """
#     Deprecated: Use /conversations/send instead.
#     This endpoint redirects to the queue-based system.
#     """
#     raise HTTPException(
#         status_code=410,
#         detail="This endpoint is deprecated. Please use /conversations/send for queue-based message processing with SSE streaming."
#     )


async def process_completion_internal(
    data: ConversationRequest,
    conversation_id: Optional[str] = None,
    request_id_param: Optional[str] = None,
):
    """Internal function for processing completions - used by message queue system

    This function processes messages and streams intermediate results via SSE if conversation_id is provided.
    Messages are saved to the database in real-time as they stream.

    Args:
        data: Chat completion request
        conversation_id: Conversation ID for SSE streaming (required for real-time updates)
        request_id_param: Request ID for SSE streaming

    Returns:
        tuple: (final_messages, saved_message_ids, latest_structured_response)
        - list of message dicts, set of IDs already saved to DB, and any
          normalized structured payload captured from the run
    """

    # Convert OpenAI messages to LangChain messages
    # Use extract_text_content to handle list content (e.g., multimodal messages)
    messages = _build_langchain_messages(data)
    request_id = request_id_param or str(uuid.uuid4())
    try:
        assert_user_has_credit(data.user_id)
    except TokenCreditExceededError as exc:
        raise _quota_exceeded_http_exception(exc) from exc
    is_background_trigger = data.kind == "background_trigger"
    emit_conversation_id = None if is_background_trigger else conversation_id
    from services.message_queue import RequestCancelledError

    agent_registration = get_registered_agent(data.agent_id)
    skill_definitions, default_skill_ids = resolve_agent_skill_definitions(
        workspace_id=data.workspace_id,
        user_id=data.user_id,
        agent_id=agent_registration.agent_id,
    )
    stream_state = _build_stream_state(data, messages, conversation_id)

    process_state = _ProcessCompletionState()
    process_state.active_sub_agent_namespace = _load_last_persisted_sub_agent_namespace(
        emit_conversation_id
    )
    if streaming_guardrails_enabled():
        _record_trace_event(
            process_state,
            event_type="guardrail_check_started",
            node_name="guardrail",
            message_type="guardrail",
            extra={"mode": "async_streaming"},
        )
        process_state.guardrail_monitor_task = asyncio.create_task(
            _run_streaming_guardrail_monitor(
                process_state,
                conversation_id=emit_conversation_id,
                request_id=request_id,
            )
        )
    connection_pool = None

    logger.debug(
        "[process_completion_internal] START - conversation_id: %s, request_id: %s, agent_id: %s",
        conversation_id,
        request_id,
        agent_registration.agent_id,
    )

    try:
        connection_pool = await get_connection_pool()
        checkpointer = AsyncPostgresSaver(connection_pool)
        await checkpointer.setup()

        config: RunnableConfig = {
            "configurable": {"thread_id": conversation_id, "checkpoint_id": None},
            "recursion_limit": DEFAULT_RECURSION_LIMIT,
            "run_id": request_id,
            "callbacks": [
                *_langfuse_callbacks(),
                token_credit_callback(
                    user_id=data.user_id,
                    workspace_id=data.workspace_id,
                    conversation_id=conversation_id,
                    request_id=request_id,
                    agent_id=agent_registration.agent_id,
                    model=data.llm_model or data.model,
                ),
            ],
            "tags": ["graph:OpenAI-Chat"],
            "metadata": {
                "model": data.model,
                "temperature": data.temperature,
                "max_tokens": data.max_tokens,
                "user_id": data.user_id,
                "workspace_id": data.workspace_id,
                "conversation_id": conversation_id,
                "request_id": request_id,
                "agent_id": agent_registration.agent_id,
                "llm_model": data.llm_model,
            },
        }

        with _langfuse_span(conversation_id) as span:
            # set input for the trace.
            if span is not None:
                span.update_trace(
                    user_id=data.user_id,
                    metadata={
                        "thread_id": conversation_id,
                        "trace_id": request_id,
                        "customer_id": data.customer_id,
                        "user_id": data.user_id,
                        "workspace_id": data.workspace_id,
                        "question": data.messages[-1],
                    },
                    input=stream_state,
                )

            compiled_graph = await _build_registered_agent(
                agent_registration,
                data,
                checkpointer,
                skill_definitions,
                default_skill_ids,
                request_id,
                conversation_id,
            )
            generator = await _build_stream_generator(
                compiled_graph,
                data,
                stream_state,
                config,
                request_id,
                conversation_id,
                agent_registration.agent_id,
                agent_registration.meta,
                skill_definitions,
                default_skill_ids,
            )

            # Process chunks and get the final result
            logger.debug(f"[Graph-Loop] Starting async generator loop for conversation {conversation_id}")

            await _raise_if_request_cancelled(request_id)
            async for chunk in generator:
                # print(f"[Graph-Loop] Chunk #{chunk_count}: {chunk}", flush=True)
                await _raise_if_request_cancelled(request_id)
                stream_mode_type, namespace, _sub_agent_namespace, state = _normalize_stream_chunk(chunk)

                if _sub_agent_namespace:
                    await _emit_sub_agent_transition(
                        process_state,
                        namespace=_sub_agent_namespace,
                        conversation_id=emit_conversation_id,
                        request_id=request_id,
                    )

                # Handle "messages" stream mode: token-level LLM output from the top-level agent
                if stream_mode_type == "messages":
                    await _handle_message_stream_chunk(
                        process_state,
                        state,
                        namespace,
                        emit_conversation_id,
                        request_id,
                    )
                    continue

                # Handle custom stream events from stream_writer
                if stream_mode_type == "custom":
                    await _handle_custom_stream_chunk(
                        process_state,
                        state,
                        emit_conversation_id,
                        request_id,
                    )
                    continue  # Skip normal processing for custom events

                if state:
                    process_state.latest_structured_response = (
                        _extract_structured_response_from_stream_state(state)
                        or process_state.latest_structured_response
                    )
                    # print(f"[Graph-Loop] Processing chunk #{chunk_count}, keys={list(state.keys()) if isinstance(state, dict) else type(state)}", flush=True)

                # ✅ Check for interrupts AFTER unpacking (interrupts appear with "updates" mode)
                if await _handle_interrupts(
                    process_state,
                    state,
                    emit_conversation_id,
                    request_id,
                ):
                    break
                await _handle_update_stream_chunk(
                    process_state,
                    state,
                    emit_conversation_id,
                    request_id,
                    agent_registration,
                )

            await _raise_if_request_cancelled(request_id)
            await _append_structured_fallback_message(
                process_state,
                agent_registration,
                emit_conversation_id,
                request_id,
            )

            # Log final message statistics
            message_count = len(process_state.final_messages)
            message_types = {}
            for msg in process_state.final_messages:
                msg_type = msg.get("type", "message")
                message_types[msg_type] = message_types.get(msg_type, 0) + 1

            logger.debug(f"[Non-streaming] Completed processing with {message_count} messages: {message_types}")

            # Give SSE stream a tiny moment to process the last queued message
            # This helps prevent race condition where we send processing_complete
            # before the stream has finished yielding the last message
            await asyncio.sleep(0.15)

            # Send processing_complete immediately after graph completes, before returning
            # This ensures it's sent right after the last content chunk
            process_state.processing_complete_sent = await _send_processing_complete(
                emit_conversation_id,
                request_id,
                failsafe=False,
            )


            # Return both messages, DB-saved IDs, and the latest structured
            # response captured during the run.
            return (
                process_state.final_messages,
                process_state.saved_message_ids,
                _coerce_structured_payload(process_state.latest_structured_response),
            )

    except RequestCancelledError:
        raise
    except GraphRecursionError:
        logger.error("GraphRecursionError: Maximum recursion limit reached")
        process_state.error_message = "Maximum recursion limit reached"
        return "Maximum recursion limit reached", set(), None
    except TokenCreditExceededError as exc:
        process_state.error_message = str(exc)
        raise _quota_exceeded_http_exception(exc) from exc
    except Exception as e:
        if not isinstance(e, (GeneratorExit, asyncio.CancelledError)):
            logger.error(f"Exception in process_completion_internal: {str(e)}", exc_info=True)
        process_state.error_message = str(e)
        return f"Error: {str(e)}", set(), None
    finally:
        process_state.guardrail_monitor_finished = True
        if process_state.guardrail_monitor_task is not None:
            process_state.guardrail_monitor_task.cancel()
            try:
                await process_state.guardrail_monitor_task
            except asyncio.CancelledError:
                pass

        # FAILSAFE: Send processing_complete if it wasn't sent yet (e.g., due to exception)
        if emit_conversation_id and not process_state.processing_complete_sent:
            await _send_processing_complete(
                emit_conversation_id,
                request_id,
                failsafe=True,
            )

        if not is_background_trigger:
            try:
                save_agent_trace(
                    request_id=request_id,
                    conversation_id=conversation_id,
                    workspace_id=data.workspace_id,
                    user_id=data.user_id,
                    agent_id=agent_registration.agent_id if agent_registration else data.agent_id,
                    payload={
                        "request": {
                            "request_id": request_id,
                            "conversation_id": conversation_id,
                            "workspace_id": data.workspace_id,
                            "user_id": data.user_id,
                            "agent_id": agent_registration.agent_id if agent_registration else data.agent_id,
                            "model": data.model,
                            "llm_model": data.llm_model,
                        },
                        "events": process_state.trace_events,
                        "final_messages": process_state.final_messages,
                        "token_usage": summarize_request_usage(request_id),
                        "latest_structured_response": _coerce_structured_payload(
                            process_state.latest_structured_response
                        ),
                        "processing_complete_sent": process_state.processing_complete_sent,
                        "error_message": process_state.error_message,
                    },
                    meta={
                        "request_id": request_id,
                        "conversation_id": conversation_id,
                        "error_message": process_state.error_message,
                    },
                )
            except Exception as trace_exc:
                logger.warning(
                    "Failed to persist agent trace for %s: %s",
                    request_id,
                    trace_exc,
                )

            try:
                seen_after_agent_ids = set()
                for event in process_state.trace_events:
                    agent_name = event.get("agent_name")
                    if not agent_name or agent_name in seen_after_agent_ids:
                        continue
                    if event.get("event_type") not in {"agent_message", "structured_fallback"}:
                        continue
                    seen_after_agent_ids.add(agent_name)
                    dispatch_trigger_event(
                        TriggerEvent(
                            trigger_type="after_agent",
                            trigger_ref=f"{request_id}:{agent_name}",
                            conversation_id=conversation_id,
                            request_id=request_id,
                            workspace_id=data.workspace_id,
                            user_id=data.user_id,
                            trigger_agent_id=agent_name,
                            llm_model=data.llm_model,
                            meta={"source": "process_completion_internal"},
                        )
                    )
            except Exception as trigger_exc:
                logger.warning(
                    "Failed to dispatch after_agent triggers for %s: %s",
                    request_id,
                    trigger_exc,
                )

        if connection_pool is not None:
            await connection_pool.close()


@router.get("/models")
async def list_models():
    """OpenAI-compatible models endpoint"""
    return {
        "object": "list",
        "data": [
            {
                "id": DEFAULT_AGENT_MODEL,
                "object": "model",
                "created": int(time.time()),
                "owned_by": "internal",
            }
        ],
    }


@router.get("/models/available")
async def list_available_models():
    """Return models whose provider API key is configured in the backend."""
    from utils.models import available_models, DEFAULT_MODEL

    return {"models": available_models(), "default": DEFAULT_MODEL}


@router.get("/agents/registered")
async def registered_agents(
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
    workspace_id: Optional[str] = Query(None),
):
    _ = db
    _ = workspace_id
    agents = list_registered_agents()
    agents = [
        agent
        for agent in agents
        if _can_access_agent_payload(agent, current_user)
    ]
    return SuccessResponse.create(
        data={"agents": agents},
        message="Registered agents retrieved successfully",
    )


@router.get("/admin/agents/metadata", response_model=SuccessResponse[AdminAgentInventoryPayload])
async def admin_agent_inventory(
    current_user: APIAuthenticatedUser = Depends(require_permission("console", "manage_agents")),
    db: Session = Depends(get_db),
    workspace_id: Optional[str] = Query(default=None),
):
    inventory = await build_admin_agent_inventory(
        current_user,
        db=db,
        workspace_id=workspace_id,
    )
    return SuccessResponse.create(
        data=inventory,
        message="Admin agent inventory retrieved successfully",
    )


@router.post("/agents/{agent_id}/invoke")
@limiter.limit(RATE_LIMIT_AGENT_INVOKE, key_func=user_key_func)
async def invoke_registered_agent_endpoint(
    request: Request,
    agent_id: str,
    data: Dict[str, Any],
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
):
    ws = (
        data.get("workspace_id") if isinstance(data, dict) else None
    ) or str(current_user.user_id)
    try:
        _ = request
        _ = db
        _ensure_agent_access(agent_id, current_user)
        try:
            assert_input_within_request_cap(
                data.get("messages") if isinstance(data, dict) else None
            )
        except RequestInputTooLargeError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        request_data = dict(data)
        request_data.setdefault("workspace_id", ws)
        # Force the billed identity server-side; only admins may act on behalf
        # of another user_id. Prevents credit-limit bypass via a spoofed body.
        request_data["user_id"] = resolve_effective_user_id(
            current_user, data.get("user_id") if isinstance(data, dict) else None
        )
        request_data["user_email"] = current_user.email
        result = await invoke_registered_agent(agent_id, request_data)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    return SuccessResponse.create(
        data={
            "messages": result.messages,
            "agent_id": agent_id,
            "structured_response": getattr(result, "structured_response", None),
        },
        message="Agent invoked successfully",
    )


async def read_state(data: ConversationRetrieveInput, db: Session):
    trace_id = str(uuid.uuid4()).replace("-", "")

    try:
        state_agent_id = _conversation_agent_id(db, data.conversation_id)
        agent_registration = get_registered_agent(state_agent_id)
        skill_definitions, default_skill_ids = resolve_agent_skill_definitions(
            workspace_id=data.workspace_id,
            user_id=data.user_id,
            agent_id=state_agent_id,
        )
        async with AsyncPostgresSaver.from_conn_string(DATABASE_URL) as checkpointer:
            await checkpointer.setup()

            config = {
                "configurable": {
                    "thread_id": str(data.conversation_id),
                    "checkpoint_id": data.checkpoint_id,
                },
                "recursion_limit": DEFAULT_RECURSION_LIMIT,
                "run_id": trace_id,
                "callbacks": _langfuse_callbacks(),
                "metadata": {
                    "user_id": data.user_id,
                    "workspace_id": data.workspace_id,
                    "thread_id": data.conversation_id,
                    "question": "",
                },
            }
            compiled_graph = await _build_registered_agent(
                agent_registration,
                ConversationRequest(
                    messages=[ChatMessage(role=MessageRole.user, content="")],
                    agent_id=state_agent_id,
                    user_id=data.user_id,
                    workspace_id=data.workspace_id,
                ),
                checkpointer,
                skill_definitions,
                default_skill_ids,
                trace_id,
                data.conversation_id,
            )
            state = await compiled_graph.aget_state(config)
            return SuccessResponse.create(
                data={"state": langgraph_dumps(state)},
                message="State retrieved successfully",
            )

    except Exception as e:
        error = str(e)
        logger.error(f"Error reading state: {error}", exc_info=True)
        raise HTTPException(status_code=422, detail=error)
