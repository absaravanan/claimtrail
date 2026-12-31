import asyncio
import inspect
import json
import logging
import os
import uuid
import sys
import socket
from datetime import datetime
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session
from sqlalchemy import and_, text

from cruds.db import SessionLocal, MessageRequests, ConversationMessages, MessageRequestStatus, Conversations
from services.sse_manager import sse_manager
from endpoints.schemas import ConversationRequest, ContextSchema, MessageRole
from endpoints.schemas import StreamState
from settings import CONVERSATIONS_DIR, DEFAULT_AGENT_MODEL, DEFAULT_RECURSION_LIMIT
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from services.resume_utils import is_resume_request, normalize_resume_text
from fastapi import HTTPException, status
from services import rbac_service
from services.token_credits import assert_user_has_credit, token_credit_callback
from services.conversation_responses import (
    build_completed_final_response_from_messages,
    load_structured_output_response_format,
    post_conversation_response_callback,
)
from agents.registry import get_registered_agent

logger = logging.getLogger(__name__)
HIDE_FROM_CONVERSATION_LIST_META_KEY = "hide_from_conversation_list"

CONVERSATION_TITLE_STYLE_SAMPLE_LIMIT = 5
TERMINAL_REQUEST_STATUSES = {
    MessageRequestStatus.COMPLETED,
    MessageRequestStatus.FAILED,
    MessageRequestStatus.CANCELLED,
}


def _recover_dead_local_queue_owners():
    """Only fail work whose recorded local worker PID is proven absent.

    Missing legacy ownership, remote hosts, permission errors and live/reused
    PIDs are deliberately left untouched. Elapsed time is not death evidence.
    """
    failed = []
    with SessionLocal() as db:
        rows = db.query(MessageRequests).filter(
            MessageRequests.status == MessageRequestStatus.PROCESSING
        ).with_for_update(skip_locked=True).all()
        for row in rows:
            owner = (row.meta or {}).get('_queue_owner') or {}
            pid = owner.get('pid')
            if owner.get('host') != socket.gethostname() or type(pid) is not int or pid <= 0:
                continue
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                error = f'backend_restart: recorded local queue worker PID {pid} exited before request completion; saved findings are preserved.'
                row.status = MessageRequestStatus.FAILED
                row.error_message = error
                row.updated_at = datetime.now()
                row.processed_at = datetime.now()
                row.meta = {**(row.meta or {}), 'interruption_reason': 'backend_restart'}
                failed.append((row.request_id, error))
            except (PermissionError, OSError):
                continue
        db.commit()
    from pathlib import Path
    from services.research.workspace import Workspace, atomic
    import time
    root = Path(os.getenv('RESEARCH_ROOT', str(Path(__file__).resolve().parents[2] / 'runs')))
    for run_id, error in failed:
        if not (root / run_id / 'manifest.json').is_file():
            continue
        try:
            ws = Workspace(run_id)
            manifest = json.loads((ws.root / 'manifest.json').read_text())
            manifest.update(status='failed', error=error, termination_reason='backend_restart', finished_at=time.time())
            atomic(ws.root / 'manifest.json', json.dumps(manifest, indent=2))
            ws.event('run_error', error=error, termination_reason='backend_restart')
        except Exception:
            logger.exception('Could not record interrupted research manifest %s', run_id)
    return len(failed)


class RequestCancelledError(Exception):
    """Raised when a queued message request is cancelled by the user."""


def _normalize_conversation_title(title: Optional[str]) -> Optional[str]:
    if not isinstance(title, str):
        return None
    normalized = title.strip()
    return normalized or None


def conversation_hidden_from_list(meta: Any) -> bool:
    if not isinstance(meta, dict):
        return False
    return bool(meta.get(HIDE_FROM_CONVERSATION_LIST_META_KEY))


def agent_hides_from_conversation_list(
    agent_id: Optional[str],
    *,
    kind: Optional[str] = None,
) -> bool:
    if not agent_id or kind == "automation":
        return False
    try:
        agent_meta = get_registered_agent(agent_id).meta or {}
    except Exception:
        logger.warning(
            "Failed to resolve agent metadata for conversation visibility: %s",
            agent_id,
        )
        return False
    return bool(agent_meta.get(HIDE_FROM_CONVERSATION_LIST_META_KEY))


def _should_include_workspace_message(
    request_id: Optional[str],
    valid_request_ids: set[str],
) -> bool:
    return bool(request_id and request_id in valid_request_ids)




class MessageQueueService:
    def __init__(self):
        self._processing = False
        self._task: Optional[asyncio.Task] = None
    
    async def start(self):
        """Start the message queue processor"""
        if not self._processing:
            try:
                _recover_dead_local_queue_owners()
            except Exception:
                logger.exception("Could not audit abandoned local queue workers")
            self._processing = True
            self._task = asyncio.create_task(self._process_queue())
            from services.autonomous_evaluation import resume_evaluations
            resume_evaluations()
            logger.info("Message queue processor started")
    
    async def stop(self):
        """Stop the message queue processor"""
        if self._processing:
            self._processing = False
            if self._task:
                self._task.cancel()
                try:
                    # Wait for the task to complete with a timeout
                    await asyncio.wait_for(self._task, timeout=5.0)
                except asyncio.CancelledError:
                    logger.info("Message queue processor task cancelled")
                except asyncio.TimeoutError:
                    logger.warning("Message queue processor did not stop within timeout")
                except Exception as e:
                    logger.error(f"Error stopping message queue processor: {e}")
            from services.autonomous_evaluation import stop_evaluations
            await stop_evaluations()
            logger.info("Message queue processor stopped")
    
    async def enqueue_message(self, 
                            conversation_id: str, 
                            user_message: str, 
                            client_message_id: Optional[str] = None,
                            agent_id: Optional[str] = None,
                            resume_message: Optional[str] = None,
                            workspace_id: Optional[str] = None,
                            user_id: Optional[str] = None,
                            customer_id: Optional[str] = None,
                            schema_name: Optional[str] = None,
                            kind: Optional[str] = None,
                            is_hidden: bool = False,
                            resume: bool = False,
                            resume_values: Optional[Dict[str, Any]] = None,
                            autonomy: Optional[int] = 3,
                            enc_token: Optional[str] = None,
                            llm_model: Optional[str] = None,
                            user_email: Optional[str] = None,
                            callback_url: Optional[str] = None,
                            response_format: Optional[Dict[str, Any]] = None,
                            hide_from_conversation_list: bool = False) -> str:
        """Add a message to the processing queue"""
        
        db = SessionLocal()
        try:
            # Create or update conversation record first
            conversation = db.query(Conversations).filter(
                Conversations.conversation_id == conversation_id
            ).first()
            
            if not conversation:
                # Create new conversation record
                conversation_meta: Dict[str, Any] = {}
                if hide_from_conversation_list:
                    conversation_meta[HIDE_FROM_CONVERSATION_LIST_META_KEY] = True
                conversation = Conversations(
                    conversation_id=conversation_id,
                    workspace_id=workspace_id,
                    is_hidden=is_hidden,
                    title=None,  # Will be set later from first message
                    meta=conversation_meta,
                )
                db.add(conversation)
                db.commit()

                conv_dir = os.path.join(CONVERSATIONS_DIR, workspace_id or "default", conversation_id)
                os.makedirs(conv_dir, exist_ok=True)
                logger.info(f"Created conversation directory: {conv_dir}")

            resolved_agent_id = agent_id or (conversation.meta or {}).get("agent_id") or "supervisor"
            if (
                rbac_service.agent_requires_internal_access(resolved_agent_id)
                and not (
                    user_id
                    and rbac_service.user_has_permission(
                        db,
                        user_id,
                        workspace_id,
                        "console",
                        "manage_agents",
                        actor_email=user_email,
                    )
                )
                and not rbac_service.user_can_access_internal_agent(user_email)
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Not authorized to use this agent.",
                )
            if rbac_service.agent_requires_restricted_permission(resolved_agent_id):
                if not rbac_service.user_has_permission(
                    db,
                    user_id,
                    workspace_id,
                    "agent",
                    "invoke_restricted",
                    actor_email=user_email,
                ):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Not authorized to use this agent.",
                    )
            conversation_meta = dict(conversation.meta or {})
            if conversation_meta.get("agent_id") != resolved_agent_id:
                conversation_meta["agent_id"] = resolved_agent_id
                conversation.meta = conversation_meta
                db.commit()
            
            if is_resume_request(resume, resume_values):
                # Resume flow: reuse the original request_id and persist the user's resume note.
                
                # Find the original request that caused the interrupt
                original_request = db.query(MessageRequests).filter(
                    MessageRequests.conversation_id == conversation_id
                ).order_by(MessageRequests.created_at.desc()).first()
                
                if not original_request:
                    raise ValueError(f"No previous request found for conversation {conversation_id}")
                
                request_id = original_request.request_id
                
                # Reset the original request to PENDING while preserving any
                # request state needed for in-place resume.
                original_request.status = MessageRequestStatus.PENDING
                original_request.user_message = user_message
                original_request_meta = dict(original_request.meta or {})
                original_request_meta.update({
                    "agent_id": resolved_agent_id,
                    "user_id": user_id,
                    "client_message_id": client_message_id,
                    "customer_id": customer_id,
                    "schema_name": schema_name,
                    "kind": kind,
                    "is_hidden": is_hidden,
                    "resume": True,
                    "resume_values": resume_values,
                    "resume_message": normalize_resume_text(resume_message or user_message),
                    "autonomy": autonomy,
                    "enc_token": enc_token,
                    "llm_model": llm_model,
                    "user_email": user_email,
                })
                if callback_url is not None:
                    original_request_meta["callback_url"] = callback_url
                if response_format is not None:
                    original_request_meta["response_format"] = response_format
                original_request.meta = original_request_meta
                original_request.updated_at = datetime.now()
                db.commit()
                
                # Persist the resume note as a user message so conversation history
                # matches what the graph will receive on resume.
                resume_message_id = str(uuid.uuid4())
                resume_msg = ConversationMessages(
                    message_id=resume_message_id,
                    conversation_id=conversation_id,
                    request_id=request_id,
                    type="message",
                    role="user",
                    content=user_message,
                    is_hidden=is_hidden,
                    meta={
                        **({"user_id": user_id} if user_id else {}),
                        **(
                            {"client_message_id": client_message_id}
                            if client_message_id
                            else {}
                        ),
                    }
                )
                db.add(resume_msg)
                db.commit()
                
                # Notify SSE connections with the resumed user message.
                await sse_manager.send_to_conversation(conversation_id, {
                    "type": "user_message",
                    "conversation_id": conversation_id,
                    "request_id": request_id,
                    "message": {
                        "id": resume_message_id,
                        "message_db_id": resume_message_id,
                        "role": "user",
                        "content": user_message,
                        "hidden": is_hidden,
                        "client_message_id": client_message_id,
                    }
                })
            else:
                # Normal flow: new request_id and user message
                request_id = str(uuid.uuid4())
                
                # Create message request record
                message_request = MessageRequests(
                    request_id=request_id,
                    conversation_id=conversation_id,
                    workspace_id=workspace_id,
                    user_message=user_message,
                    status=MessageRequestStatus.PENDING,
                    meta={
                        "agent_id": resolved_agent_id,
                        "user_id": user_id,
                        "client_message_id": client_message_id,
                        "customer_id": customer_id,
                        "schema_name": schema_name,
                        "kind": kind,
                        "is_hidden": is_hidden,
                        "resume": resume,
                        "resume_values": resume_values,
                        "resume_message": normalize_resume_text(resume_message or user_message),
                        "autonomy": autonomy,
                        "enc_token": enc_token,
                        "llm_model": llm_model,
                        "user_email": user_email,
                        "callback_url": callback_url,
                        "response_format": response_format,
                    }
                )
                db.add(message_request)
                db.commit()  # Commit the message request first
                
                # Create user message record after request is committed
                user_message_id = str(uuid.uuid4())
                user_msg = ConversationMessages(
                    message_id=user_message_id,
                    conversation_id=conversation_id,
                    request_id=request_id,
                    type="message",
                    role="user",
                    content=user_message,
                    is_hidden=is_hidden,
                    meta={
                        **({"user_id": user_id} if user_id else {}),
                        **(
                            {"client_message_id": client_message_id}
                            if client_message_id
                            else {}
                        ),
                    }
                )
                db.add(user_msg)
                db.commit()  # Commit the user message
                
                # Notify SSE connections about the new user message
                await sse_manager.send_to_conversation(conversation_id, {
                    "type": "user_message",
                    "conversation_id": conversation_id,
                    "request_id": request_id,
                    "message": {
                        "id": user_message_id,
                        "message_db_id": user_message_id,
                        "role": "user",
                        "content": user_message,
                        "hidden": is_hidden,
                        "client_message_id": client_message_id,
                    }
                })
            
            # Notify about processing start (shared by both branches)
            await sse_manager.send_to_conversation(conversation_id, {
                "type": "processing_start",
                "conversation_id": conversation_id,
                "request_id": request_id
            })
            
            logger.info(f"Enqueued message request {request_id} for conversation {conversation_id}")
            return request_id
            
        except Exception as e:
            db.rollback()
            logger.error(f"Failed to enqueue message: {e}")
            raise
        finally:
            db.close()
    
    async def _process_queue(self):
        """Process pending messages in the queue"""
        while self._processing:
            try:
                await self._process_pending_requests()
                await asyncio.sleep(1)  # Check for new requests every second
            except asyncio.CancelledError:
                logger.info("Message queue processor cancelled, shutting down gracefully")
                break
            except Exception as e:
                logger.error(f"Error in message queue processor: {e}")
                await asyncio.sleep(5)  # Wait longer on error
    
    async def _process_pending_requests(self):
        """Process all pending message requests"""
        db = SessionLocal()
        request_data_list = []
        
        try:
            # Get pending requests ordered by creation time with row-level locking
            # FOR UPDATE SKIP LOCKED ensures only one worker picks up each request
            pending_requests = db.query(MessageRequests).filter(
                MessageRequests.status == MessageRequestStatus.PENDING
            ).order_by(MessageRequests.created_at).limit(10).with_for_update(skip_locked=True).all()
            
            if not pending_requests:
                return
            
            # Immediately mark all fetched requests as PROCESSING within the same transaction
            # This prevents other workers from picking them up
            for request in pending_requests:
                request.status = MessageRequestStatus.PROCESSING
                request.updated_at = datetime.now()
                request.meta = {**(request.meta or {}), '_queue_owner': {'host': socket.gethostname(), 'pid': os.getpid()}}
            
            db.commit()
            
            # Extract data into dictionaries to avoid session issues
            # This way we can safely close the session
            for request in pending_requests:
                request_data_list.append({
                    'request_id': request.request_id,
                    'conversation_id': request.conversation_id,
                    'workspace_id': request.workspace_id,
                    'user_message': request.user_message,
                    'meta': request.meta,
                    'status': request.status,
                    'created_at': request.created_at,
                    'updated_at': request.updated_at
                })
            
            logger.info(f"Locked {len(request_data_list)} requests for processing")
            
        except Exception as e:
            db.rollback()
            logger.error(f"Failed to lock requests for processing: {e}")
            return
        finally:
            db.close()
        
        # Now process each request (outside the lock transaction)
        for request_data in request_data_list:
            try:
                await self._process_single_request(request_data)
            except Exception as e:
                logger.error(f"Failed to process request {request_data['request_id']}: {e}")
                # Mark as failed
                await self._mark_request_failed(request_data['request_id'], str(e))
    
    async def _process_single_request(self, request_data: Dict[str, Any]):
        """Process a single message request
        
        Args:
            request_data: Dictionary containing request data (not an ORM object)
        """
        logger.info(f"Processing request {request_data['request_id']}")
        
        # Note: Status is already marked as PROCESSING in _process_pending_requests
        # No need to update status again here
        if await self.is_request_cancelled(request_data["request_id"]):
            logger.info(
                "Skipping cancelled request %s before AI execution",
                request_data["request_id"],
            )
            return
        try:
            assert_user_has_credit((request_data.get("meta") or {}).get("user_id"))
            # Process with AI - now returns (messages, saved_message_ids)
            # Note: conversation history is managed by the LangGraph checkpointer,
            # so we only need to pass the new user message.
            if (request_data.get('meta') or {}).get('patent_research'):
                try:
                    result = await asyncio.wait_for(self._call_ai_service(request_data), timeout=int(os.getenv('RESEARCH_MAX_SECONDS', '600')))
                except asyncio.TimeoutError as exc:
                    raise RuntimeError('Research wall-clock budget exhausted while awaiting agent or tool response') from exc
            else:
                result = await self._call_ai_service(request_data)
            
            # Check if result is valid (not an error response).
            # process_completion_internal now returns either
            # (messages, saved_message_ids) or
            # (messages, saved_message_ids, structured_response).
            if not isinstance(result, tuple) or len(result) not in {2, 3}:
                error_msg = str(result)
                raise ValueError(f"AI service returned invalid result: {error_msg}")

            messages = result[0]
            saved_message_ids = result[1]
            
            if not isinstance(messages, list):
                error_msg = str(messages)
                raise ValueError(f"AI service returned error: {error_msg}")

            if await self.is_request_cancelled(request_data["request_id"]):
                logger.info(
                    "Skipping persistence for cancelled request %s",
                    request_data["request_id"],
                )
                return
            
            # Log the messages we received for debugging
            logger.info(f"Received {len(messages)} messages from AI service for request {request_data['request_id']}")
            logger.info(f"Already saved {len(saved_message_ids)} messages in real-time")
            
            if len(messages) == 0:
                logger.warning(f"No messages returned from AI service for request {request_data['request_id']} - this may indicate an issue")
            
            message_types = {}
            for msg in messages:
                msg_type = msg.get('type', 'message')
                message_types[msg_type] = message_types.get(msg_type, 0) + 1
            logger.info(f"Message type breakdown: {message_types}")
            
            # Note: processing_complete is now sent from within process_completion_internal in agents.py
            # right after the graph finishes streaming, for immediate delivery
            logger.info(f"[SSE] Graph completed for conversation {request_data['conversation_id']}, processing_complete already sent from graph")
            
            # Save AI response (messages not already saved in real-time)
            await self._save_ai_response(
                request_data, messages, saved_message_ids
            )
            
            # Research completion is independent of explicitly requested evaluation.
            await self._update_request_status(request_data['request_id'], MessageRequestStatus.COMPLETED)
            await self._mark_conversation_unread(request_data['conversation_id'])
            await self._maybe_post_final_response_callback(
                request_data=request_data,
                messages=messages,
            )
            from services.agent_jobs import dispatch_trigger_event
            from services.agent_triggers import TriggerEvent

            dispatch_trigger_event(
                TriggerEvent(
                    trigger_type="conversation_end",
                    trigger_ref=request_data["request_id"],
                    conversation_id=request_data["conversation_id"],
                    request_id=request_data["request_id"],
                    workspace_id=request_data.get("workspace_id"),
                    user_id=(request_data.get("meta") or {}).get("user_id"),
                    trigger_agent_id=(request_data.get("meta") or {}).get("agent_id"),
                    llm_model=(request_data.get("meta") or {}).get("llm_model"),
                    meta={"source": "message_queue"},
                )
            )
            
            logger.info(f"Successfully processed request {request_data['request_id']}")
        except RequestCancelledError:
            from services.checkpoint_history import (
                sanitize_conversation_checkpoint_history,
            )

            await sanitize_conversation_checkpoint_history(
                conversation_id=request_data["conversation_id"],
                workspace_id=request_data.get("workspace_id"),
                user_id=(request_data.get("meta") or {}).get("user_id"),
                checkpoint_namespaces=("",),
            )
            logger.info(
                "Stopped processing request %s after cancellation",
                request_data["request_id"],
            )
        except Exception as e:
            logger.error(f"Error processing request {request_data['request_id']}: {e}")
            import traceback
            traceback.print_exc()
            
            await self._mark_request_failed(request_data['request_id'], str(e))
            await self._mark_conversation_unread(request_data['conversation_id'])
            await self._maybe_post_final_response_callback(
                request_data=request_data,
                error_message=str(e),
            )
            
            # Check active connections before sending error
            connection_count = await sse_manager.get_connection_count(request_data['conversation_id'])
            logger.info(f"[SSE] Active connections for conversation {request_data['conversation_id']}: {connection_count}")
            
            # Notify SSE connections of failure
            logger.info(f"[SSE] Sending processing_error for conversation {request_data['conversation_id']}")
            error_sent_count = await sse_manager.send_to_conversation(request_data['conversation_id'], {
                "type": "processing_error",
                "conversation_id": request_data['conversation_id'],
                "request_id": request_data['request_id'],
                "error": str(e)
            })
            logger.info(f"[SSE] processing_error sent to {error_sent_count} connections")
            
            # Small delay before sending processing_complete
            await asyncio.sleep(0.1)
            
            # Send processing_complete even on error to signal completion
            logger.info(f"[SSE] Sending processing_complete after error for conversation {request_data['conversation_id']}")
            complete_sent_count = await sse_manager.send_to_conversation(request_data['conversation_id'], {
                "type": "processing_complete",
                "conversation_id": request_data['conversation_id'],
                "request_id": request_data['request_id'],
            })
            logger.info(f"[SSE] processing_complete sent to {complete_sent_count} connections after error")
            
            # Ensure processing_complete is delivered
            await asyncio.sleep(0.2)
            logger.info(f"[SSE] processing_complete delivered after error")
    
    async def _get_conversation_history(self, conversation_id: str) -> List[Dict[str, Any]]:
        """Get conversation message history (including reasoning messages)"""
        db = SessionLocal()
        try:
            messages = db.query(ConversationMessages).filter(
                ConversationMessages.conversation_id == conversation_id
            ).order_by(ConversationMessages.created_at).all()
            
            return [
                {
                    "role": msg.role,
                    "content": msg.content
                }
                for msg in messages
            ]
        finally:
            db.close()
    
    async def _call_ai_service(self, request_data: Dict[str, Any]) -> tuple:
        """Call the AI service to get response
        
        Args:
            request_data: Dictionary containing request data
            
        Returns:
            tuple: (messages, saved_message_ids) - list of message dicts and set of already-saved IDs
        """
        # Import here to avoid circular imports
        from endpoints.agents import process_completion_internal
        from services.checkpoint_history import (
            sanitize_conversation_checkpoint_history,
        )
        
        # Only pass the new user message. The LangGraph checkpointer (AsyncPostgresSaver)
        # persists full conversation history across turns, so passing the entire DB history
        # would cause duplicates (checkpointer state + DB history merged by add_messages).
        messages = [{"role": MessageRole.user, "content": request_data['user_message']}]
        
        # Create request object
        chat_request = ConversationRequest(
            model=DEFAULT_AGENT_MODEL,
            messages=messages,
            agent_id=request_data["meta"].get("agent_id", "supervisor"),
            thread_id=request_data['conversation_id'],
            workspace_id=request_data['workspace_id'] or "1",
            user_id=request_data['meta'].get("user_id"),
            user_email=request_data["meta"].get("user_email"),
            customer_id=request_data['meta'].get("customer_id"),
            schema_name=request_data['meta'].get("schema_name"),
            kind=request_data['meta'].get("kind"),
            stream=False,
            resume=request_data['meta'].get("resume", False),
            resume_values=request_data['meta'].get("resume_values"),
            resume_message=request_data['meta'].get("resume_message"),
            autonomy=request_data['meta'].get("autonomy", 3),
            enc_token=request_data['meta'].get("enc_token"),
            llm_model=request_data['meta'].get("llm_model"),
        )

        if not request_data["meta"].get("resume", False):
            await sanitize_conversation_checkpoint_history(
                conversation_id=request_data["conversation_id"],
                workspace_id=request_data.get("workspace_id"),
                user_id=request_data["meta"].get("user_id"),
                checkpoint_namespaces=("",),
            )
        
        # Process the completion with SSE streaming enabled
        # Pass conversation_id and request_id to enable intermediate message streaming
        # Returns (messages, saved_message_ids)
        result = await process_completion_internal(
            chat_request,
            conversation_id=request_data['conversation_id'],
            request_id_param=request_data['request_id']
        )
        
        return result
    
    async def _save_ai_response(self, request_data: Dict[str, Any], messages: List[Dict[str, Any]], saved_message_ids: set) -> str:
        """Save AI response to database (skip messages already saved in real-time)
        
        Args:
            request_data: Dictionary containing request data
            messages: The AI-generated response messages (can include 'reasoning' and 'message' types)
            saved_message_ids: Set of message_db_ids that were already saved during streaming
        """
        db = SessionLocal()
        try:
            db.query(MessageRequests).filter(
                MessageRequests.request_id == request_data['request_id']
            ).update({
                "conversation_id": request_data['conversation_id'],
                "messages": messages,
                "processed_at": datetime.now(),
                "updated_at": datetime.now()
            })

            saved_count = 0
            skipped_count = 0
            
            for message in messages:
                # Check if this message was already saved in real-time
                message_db_id = message.get('message_db_id')
                
                if message_db_id and message_db_id in saved_message_ids:
                    skipped_count += 1
                    logger.debug(f"[Database] Skipping already-saved message {message_db_id}")
                    continue
                
                # Generate new ID if not present (shouldn't happen, but safety net)
                if not message_db_id:
                    message_db_id = str(uuid.uuid4())
                
                message_type = message.get('type', 'message')
                message_msg = ConversationMessages(
                    message_id=message_db_id,
                    conversation_id=request_data['conversation_id'],
                    request_id=request_data['request_id'],
                    type=message_type,  # Can be 'message', 'reasoning', etc.
                    role=message['role'],
                    content=message['content'],
                    additional_kwargs=message.get('additional_kwargs')
                )
                db.add(message_msg)
                saved_count += 1
                logger.debug(f"[Database] Saving message type='{message_type}', content_length={len(message['content'])}")
            
            db.commit()
            logger.info(f"[Database] Successfully saved {saved_count} new messages, skipped {skipped_count} already-saved messages for request {request_data['request_id']}")
        except Exception as e:
            db.rollback()
            logger.error(f"[Database] Failed to save messages for request {request_data['request_id']}: {e}")
            raise
        finally:
            db.close()
    
    async def _update_request_status(self, request_id: str, status: MessageRequestStatus):
        """Update request status"""
        db = SessionLocal()
        try:
            db.query(MessageRequests).filter(
                MessageRequests.request_id == request_id
            ).update({
                "status": status,
                "updated_at": datetime.now()
            })
            db.commit()
        finally:
            db.close()

    async def is_request_cancelled(self, request_id: str) -> bool:
        db = SessionLocal()
        try:
            request = (
                db.query(MessageRequests)
                .filter(MessageRequests.request_id == request_id)
                .first()
            )
            return bool(
                request
                and request.status == MessageRequestStatus.CANCELLED
            )
        finally:
            db.close()

    async def cancel_request(
        self,
        *,
        workspace_id: str,
        conversation_id: str,
        request_id: str,
    ) -> dict[str, Any] | None:
        db = SessionLocal()
        try:
            request = (
                db.query(MessageRequests)
                .filter(
                    MessageRequests.workspace_id == workspace_id,
                    MessageRequests.conversation_id == conversation_id,
                    MessageRequests.request_id == request_id,
                )
                .first()
            )
            if request is None:
                return None

            current_status = request.status
            if current_status in TERMINAL_REQUEST_STATUSES:
                return {
                    "request_id": request.request_id,
                    "conversation_id": request.conversation_id,
                    "status": str(current_status),
                    "cancelled": current_status == MessageRequestStatus.CANCELLED,
                    "changed": False,
                }

            now = datetime.now()
            request.status = MessageRequestStatus.CANCELLED
            request.processed_at = now
            request.updated_at = now
            request.error_message = None
            meta = dict(request.meta or {})
            meta.update(
                {
                    "cancelled_at": now.isoformat(),
                    "cancelled_by": "user",
                }
            )
            request.meta = meta
            db.commit()

            return {
                "request_id": request.request_id,
                "conversation_id": request.conversation_id,
                "status": str(request.status),
                "cancelled": True,
                "changed": True,
            }
        finally:
            db.close()
    
    async def _mark_request_failed(self, request_id: str, error_message: str):
        """Mark request as failed"""
        db = SessionLocal()
        try:
            db.query(MessageRequests).filter(
                MessageRequests.request_id == request_id
            ).update({
                "status": MessageRequestStatus.FAILED,
                "error_message": error_message,
                "updated_at": datetime.now()
            })
            db.commit()
        finally:
            db.close()

    async def _build_callback_response(
        self,
        *,
        request_data: Dict[str, Any],
        messages: Optional[List[Dict[str, Any]]] = None,
        error_message: Optional[str] = None,
    ):
        meta = request_data.get("meta") or {}
        if error_message is not None:
            return {
                "conversation_id": request_data["conversation_id"],
                "request_id": request_data["request_id"],
                "status": "failed",
                "content": None,
                "detail": error_message,
                "structured_output": None,
            }

        try:
            response_format = load_structured_output_response_format(
                meta.get("response_format")
            )
            final_response = await build_completed_final_response_from_messages(
                conversation_id=request_data["conversation_id"],
                request_id=request_data["request_id"],
                messages=messages or [],
                response_format=response_format,
                llm_model=meta.get("llm_model"),
                user_id=meta.get("user_id"),
                workspace_id=request_data.get("workspace_id"),
            )
            return final_response
        except Exception as exc:
            return {
                "conversation_id": request_data["conversation_id"],
                "request_id": request_data["request_id"],
                "status": "failed",
                "content": None,
                "detail": str(exc),
                "structured_output": None,
            }

    async def _maybe_post_final_response_callback(
        self,
        *,
        request_data: Dict[str, Any],
        messages: Optional[List[Dict[str, Any]]] = None,
        error_message: Optional[str] = None,
    ) -> None:
        meta = request_data.get("meta") or {}
        callback_url = meta.get("callback_url")
        if not isinstance(callback_url, str) or not callback_url.strip():
            return

        try:
            response = await self._build_callback_response(
                request_data=request_data,
                messages=messages,
                error_message=error_message,
            )
            if isinstance(response, dict):
                from endpoints.schemas import SendMessageFinalResponse

                response = SendMessageFinalResponse(**response)
            await post_conversation_response_callback(
                callback_url=callback_url,
                response=response,
            )
        except Exception:
            logger.exception(
                "Failed to post final response callback for request %s",
                request_data.get("request_id"),
            )

    async def _mark_conversation_unread(self, conversation_id: str):
        """Flag a conversation as having an unread AI response."""
        db = SessionLocal()
        try:
            db.query(Conversations).filter(
                Conversations.conversation_id == conversation_id
            ).update({"has_unread_response": True})
            db.commit()
        except Exception as e:
            logger.error(f"Error marking conversation {conversation_id} as unread: {e}")
        finally:
            db.close()

    async def maybe_generate_conversation_title(
        self,
        *,
        conversation_id: str,
        workspace_id: Optional[str],
        user_id: Optional[str],
        llm_model: Optional[str] = None,
    ) -> Optional[str]:
        if not workspace_id or not conversation_id:
            return None

        try:
            generated_title = await self._generate_conversation_title(
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                user_id=user_id,
                llm_model=llm_model,
            )
            if not generated_title:
                return None

            return await self._persist_conversation_title(
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                title=generated_title,
            )
        except Exception:
            logger.exception(
                "Failed to generate conversation title for conversation=%s workspace=%s",
                conversation_id,
                workspace_id,
            )
            return None

    async def _generate_conversation_title(
        self,
        *,
        conversation_id: str,
        workspace_id: str,
        user_id: Optional[str],
        llm_model: Optional[str] = None,
    ) -> Optional[str]:
        db = SessionLocal()
        try:
            conversation = (
                db.query(Conversations)
                .filter(
                    Conversations.conversation_id == conversation_id,
                    Conversations.workspace_id == workspace_id,
                )
                .first()
            )
            if conversation is None:
                return None
            if _normalize_conversation_title(conversation.title):
                return None
        finally:
            db.close()

        history = await self.get_conversation_messages(
            conversation_id=conversation_id,
            workspace_id=workspace_id,
        )
        recent_titles = await self.get_recent_conversation_titles(
            workspace_id=workspace_id,
            exclude_conversation_id=conversation_id,
        )
        prompt_messages = self._build_conversation_title_prompt_messages(
            conversation_messages=history,
            recent_titles=recent_titles,
        )
        if not prompt_messages:
            return None

        from agents.sub_agents import create_configured_direct_agent

        agent = create_configured_direct_agent(
            agent_id="conversation_title_agent",
            user_id=user_id or "system",
            workspace_id=workspace_id,
            llm_model=llm_model,
            conversation_id=conversation_id,
        )
        if inspect.isawaitable(agent):
            agent = await agent

        result = await agent.ainvoke(
            {"messages": prompt_messages},
            config={
                "recursion_limit": DEFAULT_RECURSION_LIMIT,
                "callbacks": [
                    token_credit_callback(
                        user_id=user_id or "system",
                        workspace_id=workspace_id,
                        conversation_id=conversation_id,
                        agent_id="conversation_title_agent",
                        model=llm_model or DEFAULT_AGENT_MODEL,
                    )
                ],
                "metadata": {
                    "user_id": user_id or "system",
                    "workspace_id": workspace_id,
                    "conversation_id": conversation_id,
                    "agent_id": "conversation_title_agent",
                    "llm_model": llm_model,
                },
            },
            context=ContextSchema(
                user_id=user_id or "system",
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                current_agent_id="conversation_title_agent",
                current_agent_meta=dict(
                    get_registered_agent("conversation_title_agent").meta or {}
                ),
            ),
        )
        structured_response = (
            result.get("structured_response") if isinstance(result, dict) else None
        )
        title = getattr(structured_response, "title", None)
        if title is None and isinstance(structured_response, dict):
            title = structured_response.get("title")
        return _normalize_conversation_title(title)

    async def get_recent_conversation_titles(
        self,
        *,
        workspace_id: str,
        exclude_conversation_id: Optional[str] = None,
        limit: int = CONVERSATION_TITLE_STYLE_SAMPLE_LIMIT,
    ) -> List[str]:
        db = SessionLocal()
        try:
            query = (
                db.query(Conversations)
                .filter(
                    Conversations.workspace_id == workspace_id,
                    Conversations.title.isnot(None),
                )
                .order_by(Conversations.updated_at.desc())
            )
            if exclude_conversation_id:
                query = query.filter(
                    Conversations.conversation_id != exclude_conversation_id
                )

            conversations = query.limit(max(limit * 3, limit)).all()
            titles: List[str] = []
            for conversation in conversations:
                title = _normalize_conversation_title(conversation.title)
                if not title:
                    continue
                titles.append(title)
                if len(titles) >= limit:
                    break
            return titles
        finally:
            db.close()

    def _build_conversation_title_prompt_messages(
        self,
        *,
        conversation_messages: List[Dict[str, Any]],
        recent_titles: List[str],
    ) -> List[Any]:
        prompt_messages: List[Any] = []
        for message in conversation_messages:
            if message.get("type") != "message":
                continue
            if message.get("hidden"):
                continue

            role = message.get("role")
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                continue

            normalized_content = content.strip()
            if role == MessageRole.user.value:
                prompt_messages.append(HumanMessage(content=normalized_content))
            elif role == MessageRole.assistant.value:
                prompt_messages.append(AIMessage(content=normalized_content))

        if not prompt_messages:
            return []

        instruction_lines = []
        if recent_titles:
            instruction_lines.extend(
                [
                    "Recent title examples from this workspace:",
                    *[f"- {title}" for title in recent_titles],
                    "",
                ]
            )
        instruction_lines.extend(
            [
                "Generate a concise title for this conversation.",
                "Match the naming style of the examples when appropriate.",
            ]
        )
        prompt_messages.append(HumanMessage(content="\n".join(instruction_lines)))
        return prompt_messages

    async def _persist_conversation_title(
        self,
        *,
        conversation_id: str,
        workspace_id: str,
        title: str,
    ) -> Optional[str]:
        normalized_title = _normalize_conversation_title(title)
        if not normalized_title:
            return None

        db = SessionLocal()
        updated_at: Optional[str] = None
        try:
            conversation = (
                db.query(Conversations)
                .filter(
                    Conversations.conversation_id == conversation_id,
                    Conversations.workspace_id == workspace_id,
                )
                .first()
            )
            if conversation is None:
                return None
            if _normalize_conversation_title(conversation.title):
                return None

            conversation.title = normalized_title
            conversation.updated_at = datetime.now()
            db.commit()
            db.refresh(conversation)
            updated_at = (
                conversation.updated_at.isoformat()
                if conversation.updated_at
                else None
            )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        await sse_manager.send_to_conversation(
            conversation_id,
            {
                "type": "conversation_title_updated",
                "conversation_id": conversation_id,
                "title": normalized_title,
                "updated_at": updated_at,
            },
        )
        return normalized_title
    
    async def get_conversation_messages(self, conversation_id: str, workspace_id: Optional[str] = None, since: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Get conversation messages, optionally since a specific time"""
        db = SessionLocal()
        try:
            query = db.query(ConversationMessages).filter(
                ConversationMessages.conversation_id == conversation_id
            )

            valid_request_ids: set[str] | None = None
            if workspace_id:
                from sqlalchemy import select

                valid_request_rows = db.execute(
                    select(MessageRequests.request_id).filter(
                        and_(
                            MessageRequests.conversation_id == conversation_id,
                            MessageRequests.workspace_id == workspace_id,
                        )
                    )
                ).all()
                valid_request_ids = {
                    request_id
                    for (request_id,) in valid_request_rows
                    if request_id
                }

                query = query.filter(
                    and_(
                        ConversationMessages.request_id.is_not(None),
                        ConversationMessages.request_id.in_(select(MessageRequests.request_id).filter(
                            and_(
                                MessageRequests.conversation_id == conversation_id,
                                MessageRequests.workspace_id == workspace_id,
                            )
                        )),
                    )
                )

            if since:
                query = query.filter(ConversationMessages.created_at > since)

            messages = query.order_by(ConversationMessages.created_at).all()

            result = []
            dropped_orphan_messages = 0
            for msg in messages:
                if (
                    valid_request_ids is not None
                    and not _should_include_workspace_message(msg.request_id, valid_request_ids)
                ):
                    dropped_orphan_messages += 1
                    continue
                message_dict = {
                    "id": msg.message_id,
                    "type": msg.type,
                    "role": msg.role,
                    "content": msg.content,
                    "hidden": msg.is_hidden,
                    "additional_kwargs": msg.additional_kwargs,
                    "created_at": msg.created_at.isoformat(),
                    "meta": msg.meta,
                    "client_message_id": (msg.meta or {}).get("client_message_id"),
                    "request_id": msg.request_id
                }
                
                result.append(message_dict)

            if dropped_orphan_messages:
                logger.warning(
                    "Dropped %s orphaned conversation messages for conversation %s in workspace %s",
                    dropped_orphan_messages,
                    conversation_id,
                    workspace_id,
                )

            existing_recording_requests = {
                message.get("request_id")
                for message in result
                if (
                    isinstance(message.get("additional_kwargs"), dict)
                    and isinstance(
                        message["additional_kwargs"].get("ui_components"), dict
                    )
                    and message["additional_kwargs"]["ui_components"].get("name")
                    == "video_output_display_ui_component"
                )
            }
            result.sort(key=lambda message: message.get("created_at") or "")
            return result
        finally:
            db.close()
    
    async def get_all_conversations(self, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get all conversations with metadata"""
        db = SessionLocal()
        try:
            from sqlalchemy import func, desc
            
            # Query conversations from Conversations table
            if workspace_id:
                conversations_query = db.query(Conversations).filter(
                    Conversations.workspace_id == workspace_id
                ).order_by(desc(Conversations.updated_at)).all()
            else:
                conversations_query = db.query(Conversations).order_by(
                    desc(Conversations.updated_at)
                ).all()
            
            conversations = []
            for conv in conversations_query:
                if conversation_hidden_from_list(conv.meta):
                    continue
                # Get message count for this conversation
                message_count = db.query(func.count(ConversationMessages.message_id)).filter(
                    ConversationMessages.conversation_id == conv.conversation_id
                ).scalar()
                
                # Use stored title, or generate from first user message if not set
                title = conv.title
                if not title:
                    first_user_message = db.query(ConversationMessages).filter(
                        ConversationMessages.conversation_id == conv.conversation_id,
                        ConversationMessages.role == 'user'
                    ).order_by(ConversationMessages.created_at).first()
                    
                    if first_user_message and first_user_message.content:
                        title = first_user_message.content[:50]
                        if len(first_user_message.content) > 50:
                            title += "..."
                    else:
                        title = "New Conversation"
                
                conversations.append({
                    "id": conv.conversation_id,
                    "title": title,
                    "is_hidden": conv.is_hidden,
                    "created_at": conv.created_at.isoformat(),
                    "updated_at": conv.updated_at.isoformat(),
                    "message_count": message_count,
                    "meta": conv.meta
                })
            
            return conversations
            
        finally:
            db.close()

    async def search_conversations(
        self,
        *,
        workspace_id: Optional[str] = None,
        query: str,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Search conversation titles and message contents using Postgres full-text search."""
        normalized_query = (query or "").strip()
        if not normalized_query:
            return []

        db = SessionLocal()
        try:
            sql = text(
                """
                WITH search_query AS (
                    SELECT websearch_to_tsquery('english', :query) AS ts_query
                ),
                first_user_titles AS (
                    SELECT DISTINCT ON (cm.conversation_id)
                        cm.conversation_id,
                        CASE
                            WHEN cm.content IS NULL OR btrim(cm.content) = ''
                                THEN 'New Conversation'
                            WHEN length(cm.content) > 50
                                THEN left(cm.content, 50) || '...'
                            ELSE cm.content
                        END AS fallback_title
                    FROM conversation_messages cm
                    WHERE cm.role = 'user'
                    ORDER BY
                        cm.conversation_id,
                        cm.created_at ASC NULLS LAST,
                        cm.message_id ASC
                ),
                message_matches AS (
                    SELECT
                        cm.conversation_id,
                        c.workspace_id,
                        cm.message_id,
                        coalesce(nullif(c.title, ''), fut.fallback_title, 'New Conversation')
                            AS conversation_title,
                        cm.role,
                        cm.created_at,
                        cm.updated_at,
                        cm.content,
                        'message'::text AS matched_on,
                        (
                            ts_rank_cd(
                                to_tsvector('english', coalesce(cm.content, '')),
                                sq.ts_query
                            )
                            + CASE
                                WHEN to_tsvector('english', coalesce(c.title, '')) @@ sq.ts_query
                                    THEN 0.2
                                ELSE 0
                            END
                        ) AS rank,
                        ts_headline(
                            'english',
                            coalesce(cm.content, ''),
                            sq.ts_query,
                            'StartSel=, StopSel=, MaxWords=20, MinWords=8, ShortWord=2, MaxFragments=2, FragmentDelimiter= ... '
                        ) AS snippet
                    FROM conversation_messages cm
                    JOIN conversations c
                        ON c.conversation_id = cm.conversation_id
                    LEFT JOIN first_user_titles fut
                        ON fut.conversation_id = c.conversation_id
                    CROSS JOIN search_query sq
                    WHERE (:workspace_id IS NULL OR c.workspace_id = :workspace_id)
                      AND coalesce(c.meta->>'hide_from_conversation_list', 'false') <> 'true'
                      AND coalesce(cm.is_hidden, false) = false
                      AND coalesce(cm.type, 'message') = 'message'
                      AND to_tsvector('english', coalesce(cm.content, '')) @@ sq.ts_query
                ),
                title_seed AS (
                    SELECT
                        c.conversation_id,
                        c.workspace_id,
                        c.title,
                        coalesce(nullif(c.title, ''), fut.fallback_title, 'New Conversation')
                            AS conversation_title,
                        sq.ts_query,
                        ts_rank_cd(
                            to_tsvector('english', coalesce(c.title, '')),
                            sq.ts_query
                        ) + 0.4 AS title_rank
                    FROM conversations c
                    LEFT JOIN first_user_titles fut
                        ON fut.conversation_id = c.conversation_id
                    CROSS JOIN search_query sq
                    WHERE (:workspace_id IS NULL OR c.workspace_id = :workspace_id)
                      AND coalesce(c.meta->>'hide_from_conversation_list', 'false') <> 'true'
                      AND to_tsvector('english', coalesce(c.title, '')) @@ sq.ts_query
                ),
                title_matches AS (
                    SELECT DISTINCT ON (ts.conversation_id)
                        ts.conversation_id,
                        ts.workspace_id,
                        cm.message_id,
                        ts.conversation_title,
                        cm.role,
                        cm.created_at,
                        cm.updated_at,
                        cm.content,
                        'title'::text AS matched_on,
                        ts.title_rank AS rank,
                        ts_headline(
                            'english',
                            coalesce(ts.title, ''),
                            ts.ts_query,
                            'StartSel=, StopSel=, MaxWords=12, MinWords=4, ShortWord=2, MaxFragments=1'
                        ) AS snippet
                    FROM title_seed ts
                    LEFT JOIN conversation_messages cm
                        ON cm.conversation_id = ts.conversation_id
                        AND coalesce(cm.is_hidden, false) = false
                        AND coalesce(cm.type, 'message') = 'message'
                    ORDER BY
                        ts.conversation_id,
                        CASE
                            WHEN cm.content IS NULL OR btrim(cm.content) = '' THEN 1
                            ELSE 0
                        END,
                        cm.created_at DESC NULLS LAST
                ),
                combined AS (
                    SELECT * FROM message_matches
                    UNION ALL
                    SELECT * FROM title_matches
                ),
                deduped AS (
                    SELECT
                        combined.*,
                        row_number() OVER (
                            PARTITION BY combined.conversation_id, coalesce(combined.message_id, combined.matched_on)
                            ORDER BY combined.rank DESC, combined.created_at DESC NULLS LAST
                        ) AS duplicate_rank
                    FROM combined
                )
                SELECT
                    conversation_id,
                    workspace_id,
                    message_id,
                    conversation_title,
                    role,
                    created_at,
                    updated_at,
                    content,
                    matched_on,
                    rank,
                    snippet
                FROM deduped
                WHERE duplicate_rank = 1
                ORDER BY rank DESC, created_at DESC NULLS LAST
                LIMIT :limit
                """
            )
            rows = db.execute(
                sql,
                {
                    "workspace_id": workspace_id,
                    "query": normalized_query,
                    "limit": max(1, min(limit, 50)),
                },
            ).mappings().all()

            results: List[Dict[str, Any]] = []
            for row in rows:
                content = (row.get("content") or "").strip()
                title = row.get("conversation_title") or "New Conversation"
                matched_on = row.get("matched_on") or "message"
                snippet = (row.get("snippet") or "").strip()

                if matched_on == "title":
                    snippet = f"Title: {snippet or title}"
                elif not snippet:
                    snippet = content[:180] + ("..." if len(content) > 180 else "")

                results.append(
                    {
                        "conversation_id": row.get("conversation_id"),
                        "workspace_id": row.get("workspace_id"),
                        "message_id": row.get("message_id"),
                        "conversation_title": title,
                        "snippet": snippet or title,
                        "role": row.get("role"),
                        "created_at": row.get("created_at").isoformat()
                        if row.get("created_at")
                        else None,
                        "updated_at": row.get("updated_at").isoformat()
                        if row.get("updated_at")
                        else None,
                        "matched_on": matched_on,
                        "rank": float(row.get("rank") or 0.0),
                    }
                )

            return results
        finally:
            db.close()
    
    async def delete_conversation(self, conversation_id: str, workspace_id: Optional[str] = None) -> bool:
        """Delete a conversation and all its messages and requests"""
        db = SessionLocal()
        try:
            # First check if conversation exists and belongs to the workspace
            if workspace_id:
                # Verify conversation belongs to workspace
                existing_conversation = db.query(Conversations).filter(
                    and_(
                        Conversations.conversation_id == conversation_id,
                        Conversations.workspace_id == workspace_id
                    )
                ).first()
                
                if not existing_conversation:
                    logger.warning(f"Conversation {conversation_id} not found in workspace {workspace_id}")
                    return False
            else:
                # Check if conversation exists at all
                existing_conversation = db.query(Conversations).filter(
                    Conversations.conversation_id == conversation_id
                ).first()
                
                if not existing_conversation:
                    logger.warning(f"Conversation {conversation_id} not found")
                    return False
            
            # Delete all conversation messages FIRST (due to foreign key constraint on request_id)
            deleted_messages = db.query(ConversationMessages).filter(
                ConversationMessages.conversation_id == conversation_id
            ).delete()
            
            # Then delete message requests for this conversation
            if workspace_id:
                deleted_requests = db.query(MessageRequests).filter(
                    and_(
                        MessageRequests.conversation_id == conversation_id,
                        MessageRequests.workspace_id == workspace_id
                    )
                ).delete()
            else:
                deleted_requests = db.query(MessageRequests).filter(
                    MessageRequests.conversation_id == conversation_id
                ).delete()
            
            # Finally delete the conversation record
            deleted_conversation = db.query(Conversations).filter(
                Conversations.conversation_id == conversation_id
            ).delete()
            
            db.commit()
            
            logger.info(f"Deleted conversation {conversation_id}: {deleted_messages} messages, {deleted_requests} requests, {deleted_conversation} conversation record")
            return True
            
        except Exception as e:
            db.rollback()
            logger.error(f"Error deleting conversation {conversation_id}: {e}")
            raise
        finally:
            db.close()


# Global message queue service instance
message_queue_service = MessageQueueService()
