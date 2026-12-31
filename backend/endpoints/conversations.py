import logging
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends, Query
from sqlalchemy.orm import Session

import asyncio
import json
import requests
import uuid
from typing import Dict, Any
import traceback
import time
import re
import logging
from fastapi import Depends, HTTPException, BackgroundTasks, status, Request

logger = logging.getLogger(__name__)
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from typing import Optional
from sqlalchemy.orm import Session
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.errors import GraphRecursionError
from langfuse import Langfuse
from langfuse import get_client
from langchain_core.load import dumps
import traceback
from endpoints.schemas import StreamState, UpdateStateRequest
from endpoints.schemas import SuccessResponse
from langchain_core.load import dumps as langgraph_dumps
from pydantic import BaseModel

from langfuse.langchain import CallbackHandler
from langchain_core.runnables import RunnableConfig
from settings import DATABASE_URL, DEFAULT_RECURSION_LIMIT, RATE_LIMIT_CONVERSATION_SEND
from utils.rate_limit import limiter, user_key_func
from cruds.db import (
    get_db,
    MessageRequests,
    ConversationMessages,
    MessageRequestStatus,
    MessageFeedback,
)
from cruds.auth import Users
from sqlalchemy import and_, or_, func, desc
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
from endpoints.schemas import StreamState, ConversationRetrieveInput
from cruds.utils import get_connection_pool
from services.sse_manager import create_sse_stream, sse_manager
from services.message_queue import (
    agent_hides_from_conversation_list,
    conversation_hidden_from_list,
    message_queue_service,
)
from cruds.db import get_db, Conversations
from endpoints.schemas import (
    ConversationUpdateRequest,
    ConversationResponse,
    ConversationSearchResponse,
    ConversationSearchResult,
    SuccessResponse,
    MessageFeedbackUpsertRequest,
    MessageFeedbackResponse,
    MessageFeedbackListResponse,
    AdminConversationResponse,
    AdminConversationListResponse,
)
from endpoints.schemas import (
    SendMessageRequest,
    SendMessageFinalRequest,
    SendMessageResponse,
    SendMessageFinalResponse,
)
from utils.response_text import extract_final_reply_text
from services.conversation_responses import (
    build_completed_final_response_from_messages,
    extract_structured_output_from_content as _shared_extract_structured_output_from_content,
    post_conversation_response_callback as _post_conversation_response_callback,
)
from services.token_credits import (
    RequestInputTooLargeError,
    TokenCreditExceededError,
    assert_input_within_request_cap,
    assert_user_has_credit,
)
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    require_permission,
    resolve_effective_user_id,
)
from fastapi.responses import FileResponse as FastAPIFileResponse
import mimetypes

logger = logging.getLogger(__name__)

router = APIRouter()

ATTENTION_INPUT_COMPONENT_NAMES = {
    "ask_user_input",
    "dynamic_form",
    "common:dynamic-form",
}

SEND_FINAL_TIMEOUT_SECONDS = 300.0
SEND_FINAL_FAST_PATH_TIMEOUT_SECONDS = 15.0
SEND_FINAL_POLL_INTERVAL_SECONDS = 0.25
SEND_FINAL_MAX_POLL_INTERVAL_SECONDS = 1.0


def _extract_pending_attention_input_summary(additional_kwargs: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(additional_kwargs, dict):
        return None

    ui_components = additional_kwargs.get("ui_components")
    if not isinstance(ui_components, dict):
        return None

    if ui_components.get("submitted") or ui_components.get("submitted_values"):
        return None

    name = ui_components.get("name")
    if not isinstance(name, str):
        name = None

    props = ui_components.get("props")
    if not isinstance(props, dict):
        props = {}

    fields = props.get("fields")
    has_fields = isinstance(fields, list) and len(fields) > 0
    if name not in ATTENTION_INPUT_COMPONENT_NAMES and not has_fields:
        return None

    title = props.get("title")
    if not isinstance(title, str):
        title = None
    elif not title.strip():
        title = None

    description = props.get("description")
    if not isinstance(description, str):
        description = None
    elif not description.strip():
        description = None

    request_id = props.get("request_id")
    if not isinstance(request_id, str) or not request_id.strip():
        request_id = None

    return {
        "component_name": name,
        "title": title,
        "body": description or ("Needs your attention." if title else "An input form is ready for your attention."),
        "request_id": request_id,
    }


def _get_pending_attention_input_for_conversation(
    db: Session,
    *,
    conversation_id: str,
) -> Optional[Dict[str, Any]]:
    messages = (
        db.query(ConversationMessages)
        .filter(
            ConversationMessages.conversation_id == conversation_id,
            ConversationMessages.role == "assistant",
            ConversationMessages.is_hidden.is_(False),
        )
        .order_by(ConversationMessages.created_at.desc())
        .all()
    )

    for message in messages:
        summary = _extract_pending_attention_input_summary(message.additional_kwargs)
        if summary:
            return {
                "message_id": message.message_id,
                **summary,
            }

    return None


def _resolve_workspace_id(
    *,
    workspace_id: Optional[str] = None,
    current_user: Optional[APIAuthenticatedUser] = None,
    request_workspace_id: Optional[str] = None,
) -> Optional[str]:
    """Temporary compatibility shim while workspace-scoped routes are removed."""
    return workspace_id or request_workspace_id or (
        str(current_user.user_id) if current_user is not None else None
    )


def _enforce_agent_access(
    *,
    db: Session,
    current_user: APIAuthenticatedUser,
    agent_id: Optional[str],
    workspace_id: Optional[str],
) -> None:
    """Legacy RBAC compatibility shim.

    Agent-scoped workspace permissions are being removed with the old workspace
    model. Keep the hook in place so we can reintroduce fine-grained checks
    later without changing the request flow again.
    """
    _ = db
    _ = current_user
    _ = agent_id
    _ = workspace_id


async def _enqueue_conversation_message(
    *,
    workspace_id: Optional[str],
    data: SendMessageRequest | SendMessageFinalRequest,
    request: Request,
    db: Session,
    current_user: APIAuthenticatedUser,
    hide_from_conversation_list: bool = False,
) -> tuple[str, str, str]:
    effective_workspace_id = _resolve_workspace_id(
        workspace_id=workspace_id,
        current_user=current_user,
        request_workspace_id=getattr(data, "workspace_id", None),
    )
    if not effective_workspace_id:
        raise HTTPException(
            status_code=400,
            detail="No workspace context available for this conversation request.",
        )
    conversation_id = data.conversation_id or str(uuid.uuid4())
    # Bill/act as the authenticated user. A client-supplied user_id is only
    # honored for admins (see resolve_effective_user_id); this stops a caller
    # from spoofing another user or minting fresh credit pools per request.
    resolved_user_id = resolve_effective_user_id(current_user, data.user_id)
    try:
        assert_input_within_request_cap(data.message)
    except RequestInputTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    try:
        assert_user_has_credit(resolved_user_id)
    except TokenCreditExceededError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc

    # Keep forwarding an explicit legacy token if a caller still provides one,
    # but native JWT auth no longer depends on unified cookies.
    enc_token = data.enc_token or current_user.enc_token
    logger.info(
        "[enc_token] Source: %s, present: %s",
        "body"
        if data.enc_token
        else "auth_context"
        if current_user.enc_token
        else "none",
        bool(enc_token),
    )

    # Mark the resumable UI component as submitted before enqueueing.
    # `resume_values` implies `resume=True`.
    if data.resume_values:
        await _update_ui_component_message_on_resume(
            db, conversation_id, data.resume_values
        )

    _enforce_agent_access(
        db=db,
        current_user=current_user,
        agent_id=data.agent_id,
        workspace_id=effective_workspace_id,
    )

    request_id = await message_queue_service.enqueue_message(
        conversation_id=conversation_id,
        user_message=data.message,
        client_message_id=data.client_message_id,
        agent_id=data.agent_id,
        resume_message=data.resume_message,
        workspace_id=effective_workspace_id,
        user_id=resolved_user_id,
        customer_id=data.customer_id,
        schema_name=data.schema_name,
        kind=data.kind,
        is_hidden=data.is_hidden,
        resume=data.resume or bool(data.resume_values),
        resume_values=data.resume_values,
        autonomy=data.autonomy,
        enc_token=enc_token,
        llm_model=data.llm_model,
        user_email=current_user.email,
        callback_url=getattr(data, "callback_url", None),
        response_format=(
            data.response_format.model_dump(mode="json", by_alias=True)
            if getattr(data, "response_format", None) is not None
            else None
        ),
        hide_from_conversation_list=hide_from_conversation_list,
    )
    asyncio.create_task(
        message_queue_service.maybe_generate_conversation_title(
            conversation_id=conversation_id,
            workspace_id=effective_workspace_id,
            user_id=resolved_user_id,
            llm_model=data.llm_model,
        )
    )
    return request_id, effective_workspace_id, conversation_id


def _get_message_request(
    db: Session,
    *,
    workspace_id: str,
    conversation_id: str,
    request_id: str,
):
    db.expire_all()
    return (
        db.query(MessageRequests)
        .filter(
            MessageRequests.workspace_id == workspace_id,
            MessageRequests.conversation_id == conversation_id,
            MessageRequests.request_id == request_id,
        )
        .first()
    )


async def _wait_for_message_request_completion(
    db: Session,
    *,
    workspace_id: str,
    conversation_id: str,
    request_id: str,
    timeout_seconds: float = SEND_FINAL_TIMEOUT_SECONDS,
) -> tuple[str, Optional[str]]:
    deadline = time.monotonic() + timeout_seconds
    poll_interval = SEND_FINAL_POLL_INTERVAL_SECONDS

    while time.monotonic() < deadline:
        message_request = _get_message_request(
            db,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            request_id=request_id,
        )
        if message_request is None:
            return "failed", "Queued request could not be found"

        request_status = str(message_request.status)
        if request_status == MessageRequestStatus.COMPLETED.value:
            return "completed", None
        if request_status == MessageRequestStatus.CANCELLED.value:
            return "cancelled", None
        if request_status == MessageRequestStatus.FAILED.value:
            meta = (
                message_request.meta
                if isinstance(message_request.meta, dict)
                else {}
            )
            error_message = (
                message_request.error_message or meta.get("error_message")
            )
            return "failed", error_message

        await asyncio.sleep(poll_interval)
        poll_interval = min(
            poll_interval * 2,
            SEND_FINAL_MAX_POLL_INTERVAL_SECONDS,
        )

    return "timeout", (
        f"Timed out waiting for request {request_id} to complete after "
        f"{timeout_seconds:.0f} seconds"
    )


async def _emit_processing_cancelled(
    *,
    conversation_id: str,
    request_id: str,
) -> None:
    await sse_manager.send_to_conversation(
        conversation_id,
        {
            "type": "processing_cancelled",
            "conversation_id": conversation_id,
            "request_id": request_id,
        },
    )
    await sse_manager.send_to_conversation(
        conversation_id,
        {
            "type": "processing_complete",
            "conversation_id": conversation_id,
            "request_id": request_id,
        },
    )


async def _build_final_send_response(
    *,
    db: Session,
    workspace_id: str,
    conversation_id: str,
    request_id: str,
    user_id: Optional[str] = None,
    timeout_seconds: float = SEND_FINAL_TIMEOUT_SECONDS,
) -> SendMessageFinalResponse:
    request_status, detail = await _wait_for_message_request_completion(
        db,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        request_id=request_id,
        timeout_seconds=timeout_seconds,
    )

    if request_status != "completed":
        return SendMessageFinalResponse(
            conversation_id=conversation_id,
            request_id=request_id,
            status=request_status,
            detail=detail,
        )

    messages = await message_queue_service.get_conversation_messages(
        conversation_id=conversation_id,
        workspace_id=workspace_id,
    )
    return await build_completed_final_response_from_messages(
        conversation_id=conversation_id,
        request_id=request_id,
        messages=messages,
        user_id=user_id,
        workspace_id=workspace_id,
    )

async def _extract_structured_output_from_content(
    *,
    content: str,
    response_format,
    llm_model: Optional[str] = None,
    user_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        return await _shared_extract_structured_output_from_content(
            content=content,
            response_format=response_format,
            llm_model=llm_model,
            user_id=user_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            request_id=request_id,
        )
    except Exception as exc:
        detail = str(exc)
        status_code = 500 if detail == "Structured output extraction failed" else 422
        raise HTTPException(
            status_code=status_code,
            detail=detail,
        ) from exc


@router.post("/conversations/send")
@limiter.limit(RATE_LIMIT_CONVERSATION_SEND, key_func=user_key_func)
async def send_message_queued(
    data: SendMessageRequest,
    request: Request,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SendMessageResponse:
    """Send a message via the queue system"""
    try:
        request_id, _effective_workspace_id, _conversation_id = (
            await _enqueue_conversation_message(
                workspace_id=workspace_id,
                data=data,
                request=request,
                db=db,
                current_user=current_user,
                hide_from_conversation_list=False,
            )
        )

        return SendMessageResponse(
            request_id=request_id,
            status="queued",
            message="Message queued for processing",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to queue message: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/conversations/{conversation_id}/requests/{request_id}/cancel")
async def cancel_message_request(
    conversation_id: str,
    request_id: str,
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    effective_workspace_id = _resolve_workspace_id(
        workspace_id=workspace_id,
        current_user=current_user,
    )
    cancelled_request = await message_queue_service.cancel_request(
        workspace_id=effective_workspace_id,
        conversation_id=conversation_id,
        request_id=request_id,
    )
    if cancelled_request is None:
        raise HTTPException(status_code=404, detail="Request not found")

    if cancelled_request.get("cancelled") and cancelled_request.get("changed"):
        from services.checkpoint_history import (
            sanitize_conversation_checkpoint_history,
        )

        await sanitize_conversation_checkpoint_history(
            conversation_id=conversation_id,
            workspace_id=effective_workspace_id,
            user_id=current_user.user_id,
            checkpoint_namespaces=("",),
        )
        await _emit_processing_cancelled(
            conversation_id=conversation_id,
            request_id=request_id,
        )

    return SuccessResponse.create(
        data={
            "request_id": request_id,
            "conversation_id": conversation_id,
            "status": cancelled_request.get("status"),
            "cancelled": bool(cancelled_request.get("cancelled")),
        },
        message="Request cancellation processed",
    )


@router.post("/conversations/responses")
@limiter.limit(RATE_LIMIT_CONVERSATION_SEND, key_func=user_key_func)
async def create_conversation_response(
    data: SendMessageFinalRequest,
    request: Request,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SendMessageFinalResponse:
    """Send a message and wait for the final assistant reply."""
    try:
        hide_from_conversation_list = agent_hides_from_conversation_list(
            data.agent_id,
            kind=data.kind,
        )
        request_id, effective_workspace_id, conversation_id = (
            await _enqueue_conversation_message(
                workspace_id=workspace_id,
                data=data,
                request=request,
                db=db,
                current_user=current_user,
                hide_from_conversation_list=hide_from_conversation_list,
            )
        )
        response = await _build_final_send_response(
            db=db,
            workspace_id=effective_workspace_id,
            conversation_id=conversation_id,
            request_id=request_id,
            user_id=current_user.user_id,
            timeout_seconds=SEND_FINAL_FAST_PATH_TIMEOUT_SECONDS,
        )
        if response.status == "timeout":
            callback_hint = (
                " The final result will be sent to the provided callback_url."
                if data.callback_url
                else " Poll conversation status or use the conversation stream for completion."
            )
            return SendMessageFinalResponse(
                conversation_id=conversation_id,
                request_id=request_id,
                status="processing",
                detail=(
                    "Request is still processing and did not finish within the "
                    f"{SEND_FINAL_FAST_PATH_TIMEOUT_SECONDS:.0f} second fast-path window."
                    f"{callback_hint}"
                ),
            )
        if (
            data.response_format is not None
            and response.status == "completed"
            and response.content
        ):
            response.structured_output = (
                await _extract_structured_output_from_content(
                    content=response.content,
                    response_format=data.response_format,
                    llm_model=data.llm_model,
                    user_id=current_user.user_id,
                    workspace_id=effective_workspace_id,
                    conversation_id=conversation_id,
                    request_id=request_id,
                )
            )
        return response
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to return final message response: {e}")
        raise HTTPException(status_code=500, detail=str(e))


async def _update_ui_component_message_on_resume(
    db: Session, conversation_id: str, resume_values: dict
):
    """
    Find and update the most recent message with a UI component
    to mark it as submitted with the provided values.
    This is generic and works with any UI component that triggers a resume.
    """
    try:
        target_request_id = (
            str(resume_values.get("request_id")).strip()
            if isinstance(resume_values.get("request_id"), str)
            and resume_values.get("request_id")
            else None
        )
        target_session_id = (
            str(resume_values.get("session_id")).strip()
            if isinstance(resume_values.get("session_id"), str)
            and resume_values.get("session_id")
            else None
        )

        # Find messages with UI components in this conversation
        # Order by created_at descending to get the most recent one
        messages = db.query(ConversationMessages).filter(
            ConversationMessages.conversation_id == conversation_id
        ).order_by(ConversationMessages.created_at.desc()).all()

        for message in messages:
            if message.additional_kwargs:
                ui_components = message.additional_kwargs.get("ui_components")
                # Check if this message has a UI component that hasn't been submitted yet
                if ui_components and ui_components.get("name") and not ui_components.get("submitted"):
                    props = (
                        ui_components.get("props")
                        if isinstance(ui_components.get("props"), dict)
                        else {}
                    )
                    message_request_id = (
                        props.get("request_id")
                        if isinstance(props.get("request_id"), str)
                        else None
                    )
                    message_session_id = (
                        props.get("session_id")
                        if isinstance(props.get("session_id"), str)
                        else None
                    )

                    if target_request_id and message_request_id != target_request_id:
                        continue
                    if (
                        not target_request_id
                        and target_session_id
                        and message_session_id
                        and message_session_id != target_session_id
                    ):
                        continue

                    component_name = ui_components.get("name")
                    
                    # Use shared helper to update the message
                    _update_message_kwargs(
                        db,
                        message,
                        {
                            "ui_components": {
                                "submitted": True,
                                "submitted_values": resume_values
                            }
                        },
                        deep_merge_ui_components=True
                    )
                    
                    logger.info(
                        f"Updated UI component '{component_name}' in message {message.message_id} "
                        f"with submitted values in conversation {conversation_id}"
                    )

                    await sse_manager.send_to_conversation(conversation_id, {
                        "type": "ui_component_submitted",
                        "conversation_id": conversation_id,
                        "message_id": message.message_id,
                        "submitted_values": resume_values,
                    })

                    return

        if target_request_id or target_session_id:
            logger.warning(
                "No matching unsubmitted UI component found in conversation %s for "
                "request_id=%s session_id=%s",
                conversation_id,
                target_request_id,
                target_session_id,
            )
            return

        logger.warning(
            f"No unsubmitted UI component found in conversation {conversation_id}"
        )

    except Exception as e:
        logger.error(f"Error updating UI component message: {e}")
        db.rollback()


@router.get("/conversations/{conversation_id}/stream")
async def stream_conversation(
    request: Request,
    conversation_id: str,
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """SSE endpoint for real-time conversation updates"""
    effective_workspace_id = _resolve_workspace_id(
        workspace_id=workspace_id,
        current_user=current_user,
    )
    return await create_sse_stream(request, conversation_id, effective_workspace_id)


@router.get("/conversations-stream")
async def stream_all_conversations_status(
    request: Request,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """SSE endpoint for real-time status updates of all conversations in a workspace"""
    effective_workspace_id = _resolve_workspace_id(
        workspace_id=workspace_id,
        current_user=current_user,
    )
    
    async def get_all_statuses():
        """Helper to get status of all conversations"""
        # Get all conversations in the workspace
        conversations = (
            db.query(Conversations)
            .filter(Conversations.workspace_id == effective_workspace_id)
            .all()
        )
        
        conversation_statuses = []
        for conversation in conversations:
            if conversation_hidden_from_list(conversation.meta):
                continue
            pending_requests = (
                db.query(MessageRequests)
                .filter(
                    and_(
                        MessageRequests.conversation_id == conversation.conversation_id,
                        MessageRequests.workspace_id == effective_workspace_id,
                        or_(
                            MessageRequests.status == MessageRequestStatus.PENDING,
                            MessageRequests.status == MessageRequestStatus.PROCESSING,
                        ),
                    )
                )
                .count()
            )
            
            is_processing = pending_requests > 0
            pending_attention_input = _get_pending_attention_input_for_conversation(
                db,
                conversation_id=conversation.conversation_id,
            )
            
            conversation_statuses.append({
                "conversation_id": conversation.conversation_id,
                "is_processing": is_processing,
                "pending_requests": pending_requests,
                "title": conversation.title,
                "is_hidden": conversation.is_hidden,
                "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
                "pending_attention_input": pending_attention_input,
            })
        
        return conversation_statuses
    
    async def event_stream():
        try:
            # Send initial connection confirmation
            initial_statuses = await get_all_statuses()
            yield f"data: {json.dumps({'type': 'connected', 'workspace_id': effective_workspace_id, 'conversations': initial_statuses})}\n\n"
            
            # Keep track of previous state to detect changes
            previous_statuses = {c["conversation_id"]: c for c in initial_statuses}
            
            while True:
                try:
                    # Check if client disconnected
                    is_disconnected = await request.is_disconnected()
                    if is_disconnected:
                        logger.info(f"Client disconnected from workspace stream {effective_workspace_id}")
                        break
                    
                    # Wait before polling again
                    await asyncio.sleep(2.0)  # Poll every 2 seconds
                    
                    # Get current statuses
                    current_statuses = await get_all_statuses()
                    current_dict = {c["conversation_id"]: c for c in current_statuses}
                    
                    # Detect changes
                    changes = []
                    for conv_id, current in current_dict.items():
                        previous = previous_statuses.get(conv_id)
                        if not previous or current != previous:
                            changes.append(current)
                    
                    # Check for removed conversations
                    for conv_id in previous_statuses:
                        if conv_id not in current_dict:
                            changes.append({
                                "conversation_id": conv_id,
                                "removed": True
                            })
                    
                    # Send update if there are changes
                    if changes:
                        logger.info(f"Sending status update for {len(changes)} conversation(s) in workspace {effective_workspace_id}")
                        yield f"data: {json.dumps({'type': 'status_update', 'workspace_id': effective_workspace_id, 'changes': changes, 'all_statuses': current_statuses})}\n\n"
                        previous_statuses = current_dict
                    else:
                        # Send heartbeat if no changes
                        yield f"data: {json.dumps({'type': 'heartbeat', 'workspace_id': effective_workspace_id, 'timestamp': datetime.now().isoformat()})}\n\n"
                
                except asyncio.CancelledError:
                    logger.info(f"Workspace stream cancelled for {effective_workspace_id}")
                    break
                except Exception as e:
                    logger.error(f"Error in workspace stream for {effective_workspace_id}: {e}")
                    yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
                    await asyncio.sleep(5.0)  # Wait before retrying
        
        except Exception as e:
            logger.error(f"Fatal error in workspace stream for {effective_workspace_id}: {e}")
        
        finally:
            logger.info(f"Workspace stream closed for {effective_workspace_id}")
    
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
        }
    )


@router.get("/conversations/{conversation_id}/messages")
async def get_conversation_messages(
    conversation_id: str,
    since: Optional[str] = None,
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Get conversation messages, optionally since a specific timestamp"""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        since_datetime = None
        if since:
            from datetime import datetime

            since_datetime = datetime.fromisoformat(since.replace("Z", "+00:00"))

        messages = await message_queue_service.get_conversation_messages(
            conversation_id=conversation_id,
            workspace_id=effective_workspace_id,
            since=since_datetime,
        )

        return SuccessResponse.create(
            data={"messages": messages}, message="Messages retrieved successfully"
        )

    except Exception as e:
        logger.error(f"Failed to get conversation messages: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[ConversationResponse]:
    """Get a specific conversation by ID"""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        conversation_query = db.query(Conversations).filter(
            Conversations.conversation_id == conversation_id,
        )
        if effective_workspace_id:
            conversation_query = conversation_query.filter(
                Conversations.workspace_id == effective_workspace_id,
            )
        conversation = conversation_query.first()

        if not conversation:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Conversation {conversation_id} not found in "
                    f"workspace {effective_workspace_id}"
                ),
            )

        response_data = ConversationResponse(
            conversation_id=conversation.conversation_id,
            workspace_id=conversation.workspace_id,
            is_hidden=conversation.is_hidden,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            title=conversation.title,
            meta=conversation.meta,
        )

        return SuccessResponse.create(
            data=response_data, message="Conversation retrieved successfully"
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting conversation {conversation_id}: {e}")
        raise HTTPException(
            status_code=500, detail=f"Failed to get conversation: {str(e)}"
        )


@router.get("/conversations")
async def get_all_conversations(
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Get all conversation IDs and metadata"""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        conversations = await message_queue_service.get_all_conversations(
            workspace_id=effective_workspace_id
        )

        return SuccessResponse.create(
            data={"conversations": conversations},
            message="Conversations retrieved successfully",
        )

    except Exception as e:
        logger.error(f"Failed to get conversations: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/conversations-search")
async def search_conversations(
    q: str = Query(..., min_length=1, description="Full-text search query"),
    limit: int = Query(20, ge=1, le=50),
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[ConversationSearchResponse]:
    """Search conversations by title and message content."""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        normalized_query = q.strip()
        if not normalized_query:
            return SuccessResponse.create(
                data=ConversationSearchResponse(results=[], query="", total_count=0),
                message="Conversation search completed successfully",
            )

        results = await message_queue_service.search_conversations(
            workspace_id=effective_workspace_id,
            query=normalized_query,
            limit=limit,
        )

        typed_results = [ConversationSearchResult(**result) for result in results]
        return SuccessResponse.create(
            data=ConversationSearchResponse(
                results=typed_results,
                query=normalized_query,
                total_count=len(typed_results),
            ),
            message="Conversation search completed successfully",
        )
    except Exception as e:
        logger.error(f"Failed to search conversations in workspace {effective_workspace_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/admin/conversations-search")
async def search_admin_conversations(
    workspace_id: Optional[str] = Query(default=None),
    q: str = Query(..., min_length=1, description="Full-text search query"),
    limit: int = Query(20, ge=1, le=50),
    current_user: APIAuthenticatedUser = Depends(require_permission("console", "view_requests")),
) -> SuccessResponse[ConversationSearchResponse]:
    """Search conversations by title and message content across the admin-visible scope."""
    try:
        effective_workspace_id = workspace_id
        normalized_query = q.strip()
        if not normalized_query:
            return SuccessResponse.create(
                data=ConversationSearchResponse(results=[], query="", total_count=0),
                message="Conversation search completed successfully",
            )

        results = await message_queue_service.search_conversations(
            workspace_id=effective_workspace_id,
            query=normalized_query,
            limit=limit,
        )

        typed_results = [ConversationSearchResult(**result) for result in results]
        return SuccessResponse.create(
            data=ConversationSearchResponse(
                results=typed_results,
                query=normalized_query,
                total_count=len(typed_results),
            ),
            message="Conversation search completed successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to search conversations in admin scope for workspace %s: %s",
            workspace_id,
            e,
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/conversations/{conversation_id}/status")
async def get_conversation_status(
    conversation_id: str,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[dict]:
    """Get the processing status of a conversation"""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        conversation = (
            db.query(Conversations)
            .filter(
                Conversations.conversation_id == conversation_id,
                Conversations.workspace_id == effective_workspace_id,
            )
            .first()
        )

        pending_requests = (
            db.query(MessageRequests)
            .filter(
                and_(
                    MessageRequests.conversation_id == conversation_id,
                    MessageRequests.workspace_id == effective_workspace_id,
                    or_(
                        MessageRequests.status == MessageRequestStatus.PENDING,
                        MessageRequests.status == MessageRequestStatus.PROCESSING,
                    ),
                )
            )
            .count()
        )

        is_processing = pending_requests > 0
        pending_attention_input = _get_pending_attention_input_for_conversation(
            db,
            conversation_id=conversation_id,
        )

        return SuccessResponse.create(
            data={
                "conversation_id": conversation_id,
                "is_processing": is_processing,
                "pending_requests": pending_requests,
                "has_unread_response": bool(conversation.has_unread_response) if conversation else False,
                "pending_attention_input": pending_attention_input,
            },
            message="Conversation status retrieved successfully",
        )
    except Exception as e:
        logger.error(f"Error getting conversation status {conversation_id}: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Failed to get conversation status: {str(e)}"
        )


@router.get("/conversations-status")
async def get_all_conversations_status(
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[dict]:
    """Get the processing status of all conversations in a workspace"""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        # Get all conversations in the workspace
        conversations = (
            db.query(Conversations)
            .filter(Conversations.workspace_id == effective_workspace_id)
            .all()
        )

        # For each conversation, check if there are pending or processing requests
        conversation_statuses = []
        for conversation in conversations:
            if conversation_hidden_from_list(conversation.meta):
                continue
            pending_requests = (
                db.query(MessageRequests)
                .filter(
                    and_(
                        MessageRequests.conversation_id == conversation.conversation_id,
                        MessageRequests.workspace_id == effective_workspace_id,
                        or_(
                            MessageRequests.status == MessageRequestStatus.PENDING,
                            MessageRequests.status == MessageRequestStatus.PROCESSING,
                        ),
                    )
                )
                .count()
            )

            is_processing = pending_requests > 0
            pending_attention_input = _get_pending_attention_input_for_conversation(
                db,
                conversation_id=conversation.conversation_id,
            )

            conversation_statuses.append({
                "conversation_id": conversation.conversation_id,
                "is_processing": is_processing,
                "pending_requests": pending_requests,
                "title": conversation.title,
                "is_hidden": conversation.is_hidden,
                "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
                "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
                "has_unread_response": bool(conversation.has_unread_response),
                "pending_attention_input": pending_attention_input,
            })

        return SuccessResponse.create(
            data={
                "workspace_id": effective_workspace_id,
                "conversations": conversation_statuses,
                "total_conversations": len(conversation_statuses),
                "processing_count": sum(1 for c in conversation_statuses if c["is_processing"]),
            },
            message="All conversation statuses retrieved successfully",
        )
    except Exception as e:
        logger.error(f"Error getting all conversation statuses for workspace {effective_workspace_id}: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Failed to get conversation statuses: {str(e)}"
        )


@router.put("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    update_data: ConversationUpdateRequest,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[ConversationResponse]:
    """
    Update conversation metadata fields.

    Updates only the provided fields for a specific conversation.
    Fields that can be updated: is_hidden, title, meta

    Args:
        workspace_id: Workspace identifier
        conversation_id: Conversation identifier
        update_data: Fields to update (only provided fields will be updated)
        db: Database session

    Returns:
        SuccessResponse with updated conversation data

    Raises:
        HTTPException 404: If conversation not found or doesn't belong to workspace
        HTTPException 500: If database operation fails
    """
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        # Find the conversation
        conversation = (
            db.query(Conversations)
            .filter(
                Conversations.conversation_id == conversation_id,
                Conversations.workspace_id == effective_workspace_id,
            )
            .first()
        )

        if not conversation:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Conversation {conversation_id} not found in "
                    f"workspace {effective_workspace_id}"
                ),
            )

        # Update only provided fields
        update_dict = update_data.model_dump(exclude_unset=True)

        if not update_dict:
            # No fields to update, return current state
            response_data = ConversationResponse(
                conversation_id=conversation.conversation_id,
                workspace_id=conversation.workspace_id,
                is_hidden=conversation.is_hidden,
                created_at=conversation.created_at,
                updated_at=conversation.updated_at,
                title=conversation.title,
                meta=conversation.meta,
            )
            return SuccessResponse.create(
                data=response_data,
                message="No fields to update, returning current state",
            )

        # Update fields
        for field, value in update_dict.items():
            setattr(conversation, field, value)

        # Update the updated_at timestamp
        conversation.updated_at = datetime.now()

        db.commit()
        db.refresh(conversation)

        logger.info(
            f"Updated conversation {conversation_id} in workspace "
            f"{effective_workspace_id}: {update_dict}"
        )

        # Prepare response
        response_data = ConversationResponse(
            conversation_id=conversation.conversation_id,
            workspace_id=conversation.workspace_id,
            is_hidden=conversation.is_hidden,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            title=conversation.title,
            meta=conversation.meta,
        )

        return SuccessResponse.create(
            data=response_data, message="Conversation updated successfully"
        )

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error updating conversation {conversation_id}: {e}")
        raise HTTPException(
            status_code=500, detail=f"Failed to update conversation: {str(e)}"
        )


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Delete a conversation and all its messages"""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        success = await message_queue_service.delete_conversation(
            conversation_id, effective_workspace_id
        )

        if success:
            return SuccessResponse.create(
                data={"conversation_id": conversation_id},
                message="Conversation deleted successfully",
            )
        else:
            raise HTTPException(status_code=404, detail="Conversation not found")

    except Exception as e:
        logger.error(f"Failed to delete conversation {conversation_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/conversations/{conversation_id}/mark-read")
async def mark_conversation_read(
    conversation_id: str,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[dict]:
    """Clear the unread flag for a conversation when the user views it."""
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        rows = (
            db.query(Conversations)
            .filter(
                Conversations.conversation_id == conversation_id,
                Conversations.workspace_id == effective_workspace_id,
            )
            .update({"has_unread_response": False})
        )
        db.commit()

        if rows == 0:
            raise HTTPException(
                status_code=404,
                detail=f"Conversation {conversation_id} not found in workspace {effective_workspace_id}",
            )

        return SuccessResponse.create(
            data={"conversation_id": conversation_id, "has_unread_response": False},
            message="Conversation marked as read",
        )
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error marking conversation {conversation_id} as read: {e}")
        raise HTTPException(
            status_code=500, detail=f"Failed to mark conversation as read: {str(e)}"
        )


def _trim_or_none(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed if trimmed else None


def _serialize_feedback(
    feedback: MessageFeedback, user_name: Optional[str] = None
) -> MessageFeedbackResponse:
    fallback_user_name = None
    if isinstance(feedback.meta, dict):
        fallback_user_name = feedback.meta.get("user_name")

    return MessageFeedbackResponse(
        feedback_id=feedback.feedback_id,
        workspace_id=feedback.workspace_id,
        conversation_id=feedback.conversation_id,
        message_id=feedback.message_id,
        user_id=feedback.user_id,
        user_name=user_name or fallback_user_name,
        reaction=feedback.reaction,
        comment=feedback.comment,
        bug_report=feedback.bug_report,
        meta=feedback.meta or {},
        created_at=feedback.created_at,
        updated_at=feedback.updated_at,
    )


def _derive_display_name(name: Optional[str], email: Optional[str]) -> Optional[str]:
    cleaned_name = (name or "").strip()
    if cleaned_name:
        return cleaned_name

    cleaned_email = (email or "").strip()
    if cleaned_email:
        return cleaned_email

    return None


@router.post("/conversations/{conversation_id}/messages/{message_id}/feedback")
async def upsert_message_feedback(
    conversation_id: str,
    message_id: str,
    data: MessageFeedbackUpsertRequest,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[MessageFeedbackResponse]:
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        message = (
            db.query(ConversationMessages)
            .filter(
                and_(
                    ConversationMessages.message_id == message_id,
                    ConversationMessages.conversation_id == conversation_id,
                )
            )
            .first()
        )
        if not message:
            raise HTTPException(status_code=404, detail="Message not found")

        user_id = str(current_user.user_id)
        current_user_name = _derive_display_name(
            getattr(current_user, "name", None),
            getattr(current_user, "email", None),
        )

        feedback = (
            db.query(MessageFeedback)
            .filter(
                and_(
                    MessageFeedback.conversation_id == conversation_id,
                    MessageFeedback.message_id == message_id,
                    MessageFeedback.user_id == user_id,
                )
            )
            .first()
        )
        if not feedback:
            feedback = MessageFeedback(
                feedback_id=str(uuid.uuid4()),
                workspace_id=effective_workspace_id,
                conversation_id=conversation_id,
                message_id=message_id,
                user_id=user_id,
                meta={},
            )
            db.add(feedback)

        payload = data.model_dump(exclude_unset=True)
        if "reaction" in payload:
            reaction = payload.get("reaction")
            if reaction not in (None, "like", "dislike"):
                raise HTTPException(status_code=400, detail="Invalid reaction value")
            feedback.reaction = reaction
        if "comment" in payload:
            feedback.comment = _trim_or_none(payload.get("comment"))
        if "bug_report" in payload:
            feedback.bug_report = _trim_or_none(payload.get("bug_report"))
        if "meta" in payload and isinstance(payload.get("meta"), dict):
            feedback.meta = {**(feedback.meta or {}), **payload.get("meta", {})}
        if current_user_name:
            feedback.meta = {**(feedback.meta or {}), "user_name": current_user_name}

        feedback.updated_at = datetime.now()
        db.commit()
        db.refresh(feedback)

        return SuccessResponse.create(
            data=_serialize_feedback(feedback, current_user_name),
            message="Message feedback saved successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error upserting feedback for message {message_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to save feedback: {str(e)}")


@router.get("/conversations/{conversation_id}/messages/{message_id}/feedback")
async def get_message_feedback(
    conversation_id: str,
    message_id: str,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[MessageFeedbackResponse]:
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        user_id = str(current_user.user_id)
        current_user_name = getattr(current_user, "name", None)
        feedback = (
            db.query(MessageFeedback)
            .filter(
                and_(
                    MessageFeedback.workspace_id == effective_workspace_id,
                    MessageFeedback.conversation_id == conversation_id,
                    MessageFeedback.message_id == message_id,
                    MessageFeedback.user_id == user_id,
                )
            )
            .first()
        )

        if not feedback:
            empty_feedback = MessageFeedbackResponse(
                feedback_id=None,
                workspace_id=effective_workspace_id,
                conversation_id=conversation_id,
                message_id=message_id,
                user_id=user_id,
                user_name=current_user_name,
                reaction=None,
                comment=None,
                bug_report=None,
                meta={},
                created_at=None,
                updated_at=None,
            )
            return SuccessResponse.create(
                data=empty_feedback,
                message="No feedback found for message",
            )

        return SuccessResponse.create(
            data=_serialize_feedback(feedback, current_user_name),
            message="Message feedback retrieved successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting feedback for message {message_id}: {e}")
        raise HTTPException(
            status_code=500, detail=f"Failed to retrieve feedback: {str(e)}"
        )


@router.get("/feedback")
async def list_workspace_feedback(
    reaction: Optional[str] = Query(default=None),
    has_comment: Optional[bool] = Query(default=None),
    has_bug_report: Optional[bool] = Query(default=None),
    conversation_id: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[MessageFeedbackListResponse]:
    try:
        effective_workspace_id = _resolve_workspace_id(
            workspace_id=workspace_id,
            current_user=current_user,
        )
        if reaction and reaction not in ("like", "dislike"):
            raise HTTPException(status_code=400, detail="reaction must be like or dislike")

        query = db.query(MessageFeedback)
        if effective_workspace_id != "_all":
            query = query.filter(MessageFeedback.workspace_id == effective_workspace_id)

        if reaction:
            query = query.filter(MessageFeedback.reaction == reaction)
        if conversation_id:
            query = query.filter(MessageFeedback.conversation_id == conversation_id)
        if has_comment is True:
            query = query.filter(
                and_(MessageFeedback.comment.is_not(None), MessageFeedback.comment != "")
            )
        elif has_comment is False:
            query = query.filter(
                or_(MessageFeedback.comment.is_(None), MessageFeedback.comment == "")
            )
        if has_bug_report is True:
            query = query.filter(
                and_(
                    MessageFeedback.bug_report.is_not(None),
                    MessageFeedback.bug_report != "",
                )
            )
        elif has_bug_report is False:
            query = query.filter(
                or_(MessageFeedback.bug_report.is_(None), MessageFeedback.bug_report == "")
            )

        if start_date:
            start_dt = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            query = query.filter(MessageFeedback.created_at >= start_dt)
        if end_date:
            end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            query = query.filter(MessageFeedback.created_at <= end_dt)

        total_count = query.with_entities(func.count(MessageFeedback.feedback_id)).scalar() or 0
        items = (
            query.order_by(desc(MessageFeedback.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        user_ids = [item.user_id for item in items if item.user_id]
        user_name_map: Dict[str, Optional[str]] = {}
        if user_ids:
            users = db.query(Users).filter(Users.user_id.in_(user_ids)).all()
            user_name_map = {
                str(user.user_id): _derive_display_name(user.name, user.email)
                for user in users
            }

        serialized = [
            _serialize_feedback(
                item,
                user_name_map.get(str(item.user_id)),
            )
            for item in items
        ]

        return SuccessResponse.create(
            data=MessageFeedbackListResponse(
                feedback=serialized,
                total_count=total_count,
                page=page,
                page_size=page_size,
            ),
            message="Workspace feedback retrieved successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing feedback in workspace {effective_workspace_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to list workspace feedback: {str(e)}",
        )


class UpdateMessageRequest(BaseModel):
    additional_kwargs: Optional[Dict[str, Any]] = None


class SpreadsheetDraftSaveRequest(BaseModel):
    edit_diffs: list = []
    user_notes: Optional[str] = None
    saved_at: Optional[str] = None


def _get_conversation_message(
    db: Session,
    conversation_id: str,
    message_id: str,
) -> ConversationMessages:
    message = db.query(ConversationMessages).filter(
        and_(
            ConversationMessages.message_id == message_id,
            ConversationMessages.conversation_id == conversation_id,
        )
    ).first()
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    return message


def _get_spreadsheet_field_config(
    message: ConversationMessages,
    field_id: str,
) -> dict:
    additional_kwargs = message.additional_kwargs or {}
    ui_components = additional_kwargs.get("ui_components") or {}
    props = ui_components.get("props") or {}

    # Standalone spreadsheet_editor: config is in props directly
    if field_id == "spreadsheet" and (props.get("source_url") or props.get("source_path")):
        return props

    # Form-embedded spreadsheet field (legacy)
    fields = props.get("fields") or []
    for field in fields:
        if not isinstance(field, dict):
            continue
        if field.get("id") != field_id:
            continue
        if field.get("type") != "spreadsheet":
            raise HTTPException(status_code=400, detail="Requested field is not a spreadsheet field")
        return field.get("spreadsheet_config") or {}

    raise HTTPException(status_code=404, detail="Spreadsheet field not found")


def _extract_spreadsheet_source_metadata(field_config: dict) -> dict:
    workbook = field_config.get("workbook") if isinstance(field_config.get("workbook"), dict) else {}

    source_name = (
        field_config.get("source_name")
        or workbook.get("source_name")
        or "spreadsheet"
    )
    file_type = (
        field_config.get("file_type")
        or workbook.get("file_type")
    )
    source_url = field_config.get("source_url") or workbook.get("source_url")
    source_path = field_config.get("source_path") or workbook.get("source_path")
    source_kind = (
        field_config.get("source_kind")
        or workbook.get("source_kind")
        or ("url" if source_url else "path" if source_path else None)
    )

    return {
        "source_name": source_name,
        "file_type": file_type,
        "source_url": source_url,
        "source_path": source_path,
        "source_kind": source_kind,
    }


def _get_spreadsheet_draft_state(message: ConversationMessages, field_id: str) -> dict:
    additional_kwargs = message.additional_kwargs or {}
    ui_components = additional_kwargs.get("ui_components") or {}
    drafts = ui_components.get("spreadsheet_drafts") or {}
    draft = drafts.get(field_id) if isinstance(drafts, dict) else None
    return draft if isinstance(draft, dict) else {}


def _save_spreadsheet_draft_state(
    db: Session,
    message: ConversationMessages,
    field_id: str,
    draft_state: dict,
) -> ConversationMessages:
    additional_kwargs = dict(message.additional_kwargs or {})
    ui_components = dict(additional_kwargs.get("ui_components") or {})
    spreadsheet_drafts = dict(ui_components.get("spreadsheet_drafts") or {})
    spreadsheet_drafts[field_id] = draft_state
    ui_components["spreadsheet_drafts"] = spreadsheet_drafts
    additional_kwargs["ui_components"] = ui_components

    message.additional_kwargs = additional_kwargs
    message.updated_at = datetime.now()
    db.commit()
    db.refresh(message)
    return message


def _update_message_kwargs(
    db: Session,
    message: ConversationMessages,
    additional_kwargs: Dict[str, Any],
    deep_merge_ui_components: bool = False
) -> ConversationMessages:
    """
    Shared helper to update a message's additional_kwargs.
    
    Args:
        db: Database session
        message: The message to update
        additional_kwargs: New kwargs to merge
        deep_merge_ui_components: If True, deep merge ui_components instead of replacing
    
    Returns:
        The updated message
    """
    existing_kwargs = message.additional_kwargs or {}
    
    if deep_merge_ui_components and "ui_components" in additional_kwargs and "ui_components" in existing_kwargs:
        # Deep merge ui_components
        merged_ui = {**existing_kwargs.get("ui_components", {}), **additional_kwargs["ui_components"]}
        merged_kwargs = {**existing_kwargs, **additional_kwargs, "ui_components": merged_ui}
    else:
        merged_kwargs = {**existing_kwargs, **additional_kwargs}
    
    message.additional_kwargs = merged_kwargs
    message.updated_at = datetime.now()
    db.commit()
    db.refresh(message)
    
    return message


@router.get(
    "/conversations/{conversation_id}/messages/{message_id}/spreadsheet-fields/{field_id}/source"
)
async def get_spreadsheet_field_source(
    conversation_id: str,
    message_id: str,
    field_id: str,
    request: Request,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Return lightweight metadata for a spreadsheet field. The frontend
    fetches the raw file separately (directly from source_url, or via the
    /file proxy for path-based sources) and parses it client-side."""
    try:
        message = _get_conversation_message(db, conversation_id, message_id)
        field_config = _get_spreadsheet_field_config(message, field_id)
        source_meta = _extract_spreadsheet_source_metadata(field_config)
        file_type = source_meta.get("file_type")

        if file_type not in {"csv", "excel"}:
            raise HTTPException(
                status_code=400,
                detail="Spreadsheet field is missing a supported file_type (csv or excel)",
            )

        source_url = source_meta.get("source_url")
        source_path = source_meta.get("source_path")
        if not source_url and not source_path:
            raise HTTPException(
                status_code=400,
                detail="Spreadsheet field must define source_url or source_path",
            )

        draft_state = _get_spreadsheet_draft_state(message, field_id)
        has_draft = bool(draft_state.get("edit_diffs"))

        return SuccessResponse.create(
            data={
                "source_url": source_url,
                "source_path": source_path,
                "source_name": source_meta.get("source_name"),
                "file_type": file_type,
                "source_kind": source_meta.get("source_kind"),
                "draft": {
                    "has_draft": has_draft,
                    "edit_diffs": draft_state.get("edit_diffs", []),
                    "user_notes": draft_state.get("user_notes", ""),
                    "saved_at": draft_state.get("saved_at"),
                },
            },
            message="Spreadsheet source metadata loaded successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Error loading spreadsheet source for conversation %s message %s field %s: %s",
            conversation_id,
            message_id,
            field_id,
            e,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to load spreadsheet source: {str(e)}",
        )


@router.get(
    "/conversations/{conversation_id}/messages/{message_id}/spreadsheet-fields/{field_id}/file"
)
async def get_spreadsheet_field_file(
    conversation_id: str,
    message_id: str,
    field_id: str,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Proxy endpoint that streams the raw spreadsheet file for path-based
    sources. URL-based sources are fetched directly by the frontend."""
    import os
    try:
        message = _get_conversation_message(db, conversation_id, message_id)
        field_config = _get_spreadsheet_field_config(message, field_id)
        source_meta = _extract_spreadsheet_source_metadata(field_config)

        source_path = source_meta.get("source_path")
        if not source_path:
            raise HTTPException(
                status_code=400,
                detail="This endpoint is only for path-based spreadsheet sources",
            )

        if not os.path.exists(source_path):
            raise HTTPException(status_code=404, detail="Source file not found on server")

        media_type, _ = mimetypes.guess_type(source_path)
        return FastAPIFileResponse(
            path=source_path,
            media_type=media_type or "application/octet-stream",
            filename=os.path.basename(source_path),
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Error serving spreadsheet file for conversation %s message %s field %s: %s",
            conversation_id,
            message_id,
            field_id,
            e,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to serve spreadsheet file: {str(e)}",
        )


@router.post(
    "/conversations/{conversation_id}/messages/{message_id}/spreadsheet-fields/{field_id}/draft"
)
async def save_spreadsheet_field_draft(
    conversation_id: str,
    message_id: str,
    field_id: str,
    payload: SpreadsheetDraftSaveRequest,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Persist sparse edit diffs for a spreadsheet field without resuming the agent."""
    try:
        message = _get_conversation_message(db, conversation_id, message_id)
        _get_spreadsheet_field_config(message, field_id)

        saved_at = payload.saved_at or datetime.utcnow().isoformat() + "Z"
        draft_state = {
            "edit_diffs": payload.edit_diffs,
            "user_notes": payload.user_notes or "",
            "saved_at": saved_at,
        }
        _save_spreadsheet_draft_state(db, message, field_id, draft_state)

        return SuccessResponse.create(
            data={
                "field_id": field_id,
                "draft": draft_state,
            },
            message="Spreadsheet draft saved successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(
            "Error saving spreadsheet draft for conversation %s message %s field %s: %s",
            conversation_id,
            message_id,
            field_id,
            e,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to save spreadsheet draft: {str(e)}",
        )


@router.patch("/conversations/{conversation_id}/messages/{message_id}")
async def update_message(
    conversation_id: str,
    message_id: str,
    update_data: UpdateMessageRequest,
    workspace_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Update a message's additional_kwargs (e.g., to mark UI component as submitted)"""
    try:
        message = _get_conversation_message(db, conversation_id, message_id)

        # Update using shared helper
        if update_data.additional_kwargs is not None:
            message = _update_message_kwargs(
                db, message, update_data.additional_kwargs, deep_merge_ui_components=True
            )

        logger.info(f"Updated message {message_id} in conversation {conversation_id}")

        return SuccessResponse.create(
            data={
                "message_id": message.message_id,
                "additional_kwargs": message.additional_kwargs
            },
            message="Message updated successfully"
        )

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error updating message {message_id}: {e}")
        raise HTTPException(
            status_code=500, detail=f"Failed to update message: {str(e)}"
        )


@router.get("/admin/conversations")
async def list_admin_conversations(
    request: Request,
    workspace_id: Optional[str] = Query(default=None),
    user_name: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    sort_by: Optional[str] = Query(default="updated_at"),
    sort_order: Optional[str] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: APIAuthenticatedUser = Depends(require_permission("console", "view_requests")),
    db: Session = Depends(get_db),
) -> SuccessResponse[AdminConversationListResponse]:
    """List all conversations with user info, filtering, sorting, and pagination."""
    try:
        effective_workspace_id = workspace_id
        filter_by_workspace = effective_workspace_id is not None and effective_workspace_id.strip() != ""

        # Build a subquery to get the first user_id per conversation from message_requests
        req_base = db.query(
            MessageRequests.conversation_id,
            func.min(MessageRequests.created_at).label("first_created"),
        )
        if filter_by_workspace:
            req_base = req_base.filter(MessageRequests.workspace_id == effective_workspace_id)
        first_request_subq = req_base.group_by(MessageRequests.conversation_id).subquery()

        first_request_user = (
            db.query(
                MessageRequests.conversation_id,
                MessageRequests.meta["user_id"].astext.label("user_id"),
            )
            .join(
                first_request_subq,
                and_(
                    MessageRequests.conversation_id == first_request_subq.c.conversation_id,
                    MessageRequests.created_at == first_request_subq.c.first_created,
                ),
            )
            .subquery()
        )

        # If user_name filter is set, find matching conversations via two paths:
        # 1) Users table (native JWT users with name/email)
        # 2) legacy user_id values stored in request metadata
        user_filter_conv_ids = None
        if user_name and user_name.strip():
            regex = user_name.strip()

            # Validate regex; if invalid, escape it so it matches literally
            try:
                re.compile(regex)
            except re.error:
                regex = re.escape(regex)

            ilike_pattern = f"%{regex}%"

            # Path 1: match against Users table (name, email, or user_id)
            matching_user_ids = set()
            try:
                matching_users = (
                    db.query(Users.user_id)
                    .filter(
                        or_(
                            Users.name.op("~*")(regex),
                            Users.email.op("~*")(regex),
                            Users.user_id.op("~*")(regex),
                        )
                    )
                    .all()
                )
                matching_user_ids = {
                    str(u.user_id) for u in matching_users
                }
            except Exception:
                logger.exception("Admin conversations: regex search on Users table failed for pattern %r, falling back to ILIKE", regex)
                db.rollback()
                try:
                    matching_users = (
                        db.query(Users.user_id)
                        .filter(
                            or_(
                                Users.name.ilike(ilike_pattern),
                                Users.email.ilike(ilike_pattern),
                                Users.user_id.ilike(ilike_pattern),
                            )
                        )
                        .all()
                    )
                    matching_user_ids = {
                        str(u.user_id) for u in matching_users
                    }
                except Exception:
                    logger.exception("Admin conversations: ILIKE fallback on Users table also failed for pattern %r", regex)
                    db.rollback()

            # Path 2: match user_id stored in message_requests.meta
            meta_conv_ids = set()
            try:
                meta_matches = (
                    db.query(
                        first_request_user.c.conversation_id
                    )
                    .filter(
                        first_request_user.c.user_id.op("~*")(
                            regex
                        )
                    )
                    .all()
                )
                meta_conv_ids = {
                    r.conversation_id for r in meta_matches
                }
            except Exception:
                logger.exception("Admin conversations: regex search on meta user_id failed for pattern %r, falling back to ILIKE", regex)
                db.rollback()
                try:
                    meta_matches = (
                        db.query(
                            first_request_user.c.conversation_id
                        )
                        .filter(
                            first_request_user.c.user_id.ilike(
                                ilike_pattern
                            )
                        )
                        .all()
                    )
                    meta_conv_ids = {
                        r.conversation_id for r in meta_matches
                    }
                except Exception:
                    logger.exception("Admin conversations: ILIKE fallback on meta user_id also failed for pattern %r", regex)
                    db.rollback()

            # Path 1 -> conversation_ids
            users_conv_ids: set[str] = set()
            if matching_user_ids:
                rows = (
                    db.query(
                        first_request_user.c.conversation_id
                    )
                    .filter(
                        first_request_user.c.user_id.in_(
                            matching_user_ids
                        )
                    )
                    .all()
                )
                users_conv_ids = {
                    r.conversation_id for r in rows
                }

            user_filter_conv_ids = users_conv_ids | meta_conv_ids

        # Base conversations query
        conv_query = db.query(Conversations)
        if filter_by_workspace:
            conv_query = conv_query.filter(
                Conversations.workspace_id == effective_workspace_id
            )

        # Date filters
        if start_date:
            start_dt = datetime.fromisoformat(
                start_date.replace("Z", "+00:00")
            )
            conv_query = conv_query.filter(
                Conversations.created_at >= start_dt
            )
        if end_date:
            end_dt = datetime.fromisoformat(
                end_date.replace("Z", "+00:00")
            )
            conv_query = conv_query.filter(
                Conversations.created_at <= end_dt
            )

        # Apply user filter
        if user_filter_conv_ids is not None:
            if user_filter_conv_ids:
                conv_query = conv_query.filter(
                    Conversations.conversation_id.in_(
                        user_filter_conv_ids
                    )
                )
            else:
                conv_query = conv_query.filter(
                    Conversations.conversation_id == None  # noqa: E711
                )

        total_count = conv_query.with_entities(func.count(Conversations.conversation_id)).scalar() or 0

        # Sorting
        sort_column = {
            "updated_at": Conversations.updated_at,
            "created_at": Conversations.created_at,
            "title": Conversations.title,
        }.get(sort_by, Conversations.updated_at)

        order_fn = sort_column.asc() if sort_order == "asc" else sort_column.desc()
        conv_query = conv_query.order_by(order_fn)

        # Pagination
        conversations = conv_query.offset((page - 1) * page_size).limit(page_size).all()

        if not conversations:
            return SuccessResponse.create(
                data=AdminConversationListResponse(
                    conversations=[], total_count=total_count, page=page, page_size=page_size
                ),
                message="Admin conversations retrieved successfully",
            )

        conv_ids = [c.conversation_id for c in conversations]

        # Get user_id for each conversation
        user_id_rows = (
            db.query(
                first_request_user.c.conversation_id,
                first_request_user.c.user_id,
            )
            .filter(first_request_user.c.conversation_id.in_(conv_ids))
            .all()
        )
        conv_user_map = {row.conversation_id: row.user_id for row in user_id_rows}

        # Resolve user names/emails
        all_user_ids = [uid for uid in conv_user_map.values() if uid]
        user_info_map: Dict[str, tuple] = {}
        if all_user_ids:
            users = db.query(Users).filter(Users.user_id.in_(all_user_ids)).all()
            user_info_map = {
                str(u.user_id): (_derive_display_name(u.name, u.email), u.email)
                for u in users
            }

        # Message counts per conversation
        msg_counts = (
            db.query(
                ConversationMessages.conversation_id,
                func.count(ConversationMessages.message_id).label("cnt"),
            )
            .filter(ConversationMessages.conversation_id.in_(conv_ids))
            .group_by(ConversationMessages.conversation_id)
            .all()
        )
        msg_count_map = {row.conversation_id: row.cnt for row in msg_counts}

        # Build response
        result = []
        for conv in conversations:
            uid = conv_user_map.get(conv.conversation_id)
            uname, uemail = user_info_map.get(uid, (None, None)) if uid else (None, None)

            title = conv.title
            if not title:
                first_user_msg = (
                    db.query(ConversationMessages.content)
                    .filter(
                        ConversationMessages.conversation_id == conv.conversation_id,
                        ConversationMessages.role == "user",
                    )
                    .order_by(ConversationMessages.created_at)
                    .first()
                )
                if first_user_msg and first_user_msg.content:
                    title = first_user_msg.content[:80]
                    if len(first_user_msg.content) > 80:
                        title += "..."
                else:
                    title = "New Conversation"

            result.append(
                AdminConversationResponse(
                    conversation_id=conv.conversation_id,
                    workspace_id=conv.workspace_id,
                    title=title,
                    is_hidden=conv.is_hidden,
                    created_at=conv.created_at,
                    updated_at=conv.updated_at,
                    message_count=msg_count_map.get(conv.conversation_id, 0),
                    user_id=uid,
                    user_name=uname,
                    user_email=uemail,
                )
            )

        # If sorting by user_name or message_count, sort in Python after enrichment
        if sort_by == "user_name":
            result.sort(
                key=lambda r: (r.user_name or r.user_email or "").lower(),
                reverse=(sort_order == "desc"),
            )
        elif sort_by == "message_count":
            result.sort(key=lambda r: r.message_count, reverse=(sort_order == "desc"))

        return SuccessResponse.create(
            data=AdminConversationListResponse(
                conversations=result,
                total_count=total_count,
                page=page,
                page_size=page_size,
            ),
            message="Admin conversations retrieved successfully",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing admin conversations for workspace {workspace_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to list admin conversations: {str(e)}",
        )
