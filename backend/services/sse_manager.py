import asyncio
import json
import logging
from typing import Dict, Set, Optional, Any
from datetime import datetime
from fastapi import Request
from fastapi.responses import StreamingResponse
import uuid
import redis.asyncio as aioredis
import os

logger = logging.getLogger(__name__)


class SSEConnection:
    def __init__(self, conversation_id: str, queue: asyncio.Queue):
        self.conversation_id = conversation_id
        self.queue = queue
        self.connected = True
        self.last_ping = datetime.now()
    
    async def send_message(self, message: dict):
        """Send a message to this SSE connection"""
        if self.connected:
            try:
                await self.queue.put(message)
                return True
            except Exception as e:
                logger.error(f"Failed to send message to SSE connection {self.conversation_id}: {e}")
                self.connected = False
                return False
        return False
    
    def disconnect(self):
        """Mark connection as disconnected"""
        self.connected = False


class SSEManager:
    def __init__(self):
        # Dict[conversation_id, Set[SSEConnection]]
        self.connections: Dict[str, Set[SSEConnection]] = {}
        self._lock = asyncio.Lock()
        self._redis_client: Optional[aioredis.Redis] = None
        self._pubsub: Optional[aioredis.client.PubSub] = None
        self._subscriber_task: Optional[asyncio.Task] = None
        self._subscribed_channels: Set[str] = set()
        self._initialized = False
        # Track recently sent message IDs to prevent duplicate delivery (Redis pub/sub echo)
        self._recent_message_ids: Set[str] = set()
        self._message_id_lock = asyncio.Lock()
        # Track conversations already warned about having no connections to avoid log flooding
        self._no_connection_warned: Set[str] = set()
    
    async def initialize(self):
        """Initialize Redis connection and pub/sub"""
        if self._initialized:
            return
        
        try:
            redis_url = os.getenv("REDIS_URL", "redis://:myredissecret@redis:6379/0")
            self._redis_client = await aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=True
            )
            self._pubsub = self._redis_client.pubsub()
            
            # Start the subscriber task
            self._subscriber_task = asyncio.create_task(self._redis_subscriber())
            self._initialized = True
            logger.info("SSEManager Redis connection initialized")
        except Exception as e:
            logger.error(f"Failed to initialize Redis for SSEManager: {e}")
            # Fall back to in-memory only mode
            self._initialized = True
    
    async def shutdown(self):
        """Shutdown Redis connections"""
        if self._subscriber_task:
            self._subscriber_task.cancel()
            try:
                await self._subscriber_task
            except asyncio.CancelledError:
                pass
        
        if self._pubsub:
            await self._pubsub.close()
        
        if self._redis_client:
            await self._redis_client.close()
        
        logger.info("SSEManager Redis connection closed")
    
    def _get_channel_name(self, conversation_id: str) -> str:
        """Get Redis channel name for a conversation"""
        return f"sse:conversation:{conversation_id}"
    
    async def _redis_subscriber(self):
        """Background task to listen to Redis pub/sub messages"""
        if not self._pubsub:
            return
        
        try:
            while True:
                try:
                    # Check for new subscriptions
                    async with self._lock:
                        for conversation_id in self.connections.keys():
                            channel = self._get_channel_name(conversation_id)
                            if channel not in self._subscribed_channels:
                                await self._pubsub.subscribe(channel)
                                self._subscribed_channels.add(channel)
                                logger.info(f"[SSE-Manager] Subscribed to Redis channel: {channel}")
                    
                    # Only try to get messages if we have active subscriptions
                    if self._subscribed_channels:
                        # Listen for messages with timeout
                        message = await asyncio.wait_for(
                            self._pubsub.get_message(ignore_subscribe_messages=True),
                            timeout=1.0
                        )
                        
                        if message and message["type"] == "message":
                            # Parse and forward message to local connections
                            try:
                                data = json.loads(message["data"])
                                conversation_id = data.get("conversation_id")
                                message_type = data.get("type", "unknown")
                                internal_msg_id = data.get("_internal_msg_id")
                                
                                # Check if we already sent this message locally (prevent duplicate)
                                if internal_msg_id:
                                    async with self._message_id_lock:
                                        if internal_msg_id in self._recent_message_ids:
                                            logger.debug(f"[SSE-Manager] Skipping duplicate message {internal_msg_id} from Redis echo")
                                            continue
                                
                                if conversation_id:
                                    logger.debug(f"[SSE-Manager] Redis subscriber received message type '{message_type}' for conversation {conversation_id}")
                                    
                                    # Remove internal message ID before forwarding to clients
                                    if "_internal_msg_id" in data:
                                        del data["_internal_msg_id"]
                                    
                                    sent_count = await self._send_to_local_connections(conversation_id, data)
                                    logger.debug(f"[SSE-Manager] Forwarded to {sent_count} local connections")
                            except json.JSONDecodeError as e:
                                logger.error(f"Failed to parse Redis message: {e}")
                    else:
                        # No active subscriptions, just wait a bit
                        await asyncio.sleep(1.0)
                
                except asyncio.TimeoutError:
                    # No message received, continue
                    continue
                except asyncio.CancelledError:
                    logger.info("Redis subscriber task cancelled")
                    break
                except Exception as e:
                    logger.error(f"Error in Redis subscriber: {e}")
                    await asyncio.sleep(1)
        
        finally:
            # Unsubscribe from all channels
            if self._subscribed_channels:
                try:
                    await self._pubsub.unsubscribe(*self._subscribed_channels)
                    self._subscribed_channels.clear()
                except Exception as e:
                    logger.error(f"Error unsubscribing from Redis channels: {e}")
    
    async def _send_to_local_connections(self, conversation_id: str, message: dict) -> int:
        """Send a message only to local connections (on this worker)"""
        sent_count = 0
        
        # Remove internal message ID before sending to clients
        message_to_send = {k: v for k, v in message.items() if k != "_internal_msg_id"}
        message_type = message_to_send.get("type", "unknown")
        
        async with self._lock:
            if conversation_id in self.connections:
                logger.debug(f"[SSE-Manager] Attempting to send '{message_type}' to {len(self.connections[conversation_id])} connection(s)")
                connections_to_remove = []
                
                for connection in self.connections[conversation_id]:
                    if await connection.send_message(message_to_send):
                        sent_count += 1
                    else:
                        logger.warning(f"[SSE-Manager] Failed to send to a connection, marking for removal")
                        connections_to_remove.append(connection)
                
                # Remove disconnected connections
                for connection in connections_to_remove:
                    self.connections[conversation_id].discard(connection)
                
                # Clean up empty conversation entries
                if not self.connections[conversation_id]:
                    logger.info(f"[SSE-Manager] No more connections for conversation {conversation_id}, cleaning up")
                    del self.connections[conversation_id]
            else:
                if conversation_id not in self._no_connection_warned:
                    logger.warning(f"[SSE-Manager] No connections found for conversation {conversation_id} when trying to send '{message_type}' (further occurrences suppressed)")
                    self._no_connection_warned.add(conversation_id)
                else:
                    logger.debug(f"[SSE-Manager] No connections found for conversation {conversation_id} when trying to send '{message_type}'")
        
        if sent_count > 0:
            self._no_connection_warned.discard(conversation_id)
            logger.debug(f"[SSE-Manager] Successfully sent '{message_type}' to {sent_count} local connection(s)")
        else:
            if conversation_id in self._no_connection_warned:
                logger.debug(f"[SSE-Manager] Failed to send '{message_type}' - no active connections")
            else:
                logger.warning(f"[SSE-Manager] Failed to send '{message_type}' - no active connections")
        return sent_count
    
    async def add_connection(self, conversation_id: str) -> SSEConnection:
        """Add a new SSE connection for a conversation"""
        # Ensure Redis is initialized
        if not self._initialized:
            await self.initialize()
        
        async with self._lock:
            if conversation_id not in self.connections:
                self.connections[conversation_id] = set()
            
            queue = asyncio.Queue()
            connection = SSEConnection(conversation_id, queue)
            self.connections[conversation_id].add(connection)
            
            self._no_connection_warned.discard(conversation_id)
            total_connections = len(self.connections[conversation_id])
            logger.info(f"[SSE-Manager] Added SSE connection for conversation {conversation_id} (total: {total_connections})")
            return connection
    
    async def remove_connection(self, conversation_id: str, connection: SSEConnection):
        """Remove an SSE connection"""
        async with self._lock:
            if conversation_id in self.connections:
                self.connections[conversation_id].discard(connection)
                remaining = len(self.connections[conversation_id])
                if not self.connections[conversation_id]:
                    del self.connections[conversation_id]
                    logger.info(f"[SSE-Manager] Removed LAST SSE connection for conversation {conversation_id}")
                else:
                    logger.info(f"[SSE-Manager] Removed SSE connection for conversation {conversation_id}, {remaining} remaining")
            else:
                logger.warning(f"[SSE-Manager] Attempted to remove connection for {conversation_id} but conversation not in connections dict")
            
            connection.disconnect()
    
    async def send_to_conversation(self, conversation_id: str, message: dict) -> int:
        """Send a message to all connections for a conversation (across all workers via Redis)"""
        message_type = message.get("type", "unknown")
        
        # Add a unique message ID to prevent duplicate delivery via Redis pub/sub echo
        message_id = f"{conversation_id}:{message_type}:{uuid.uuid4().hex[:8]}"
        message["_internal_msg_id"] = message_id
        if "timestamp" not in message:
            message["timestamp"] = datetime.now().isoformat()
        
        logger.debug(f"[SSE-Manager] send_to_conversation called for conversation {conversation_id}, type '{message_type}', internal_id {message_id}")
        
        # Track this message ID to prevent duplicate delivery when Redis echoes it back
        async with self._message_id_lock:
            self._recent_message_ids.add(message_id)
            # Limit the size of the set to prevent memory growth (keep last 1000)
            if len(self._recent_message_ids) > 1000:
                # Remove oldest entries (simple approach: clear half when threshold reached)
                to_remove = list(self._recent_message_ids)[:500]
                for msg_id in to_remove:
                    self._recent_message_ids.discard(msg_id)
        
        # First, send directly to local connections for immediate delivery
        local_count = await self._send_to_local_connections(conversation_id, message)
        logger.debug(f"[SSE-Manager] Sent message type '{message_type}' to {local_count} local connections")
        
        # Then publish to Redis for other workers
        if self._redis_client:
            try:
                channel = self._get_channel_name(conversation_id)
                await self._redis_client.publish(channel, json.dumps(message))
                logger.debug(f"[SSE-Manager] Published message type '{message_type}' to Redis channel {channel}")
            except Exception as e:
                logger.error(f"[SSE-Manager] Failed to publish message type '{message_type}' to Redis: {e}")
                # Local delivery already succeeded, so return that count
                return local_count
        else:
            # If Redis is not available, only local delivery happened
            logger.warning(f"[SSE-Manager] Redis not available for message type '{message_type}', sent to local connections only")
        
        # Return count of locally delivered messages
        return local_count
    
    async def get_connection_count(self, conversation_id: str) -> int:
        """Get the number of active connections for a conversation"""
        async with self._lock:
            return len(self.connections.get(conversation_id, set()))
    
    async def cleanup_disconnected(self):
        """Clean up disconnected connections"""
        async with self._lock:
            conversations_to_remove = []
            
            for conversation_id, connections in self.connections.items():
                connections_to_remove = [conn for conn in connections if not conn.connected]
                
                for connection in connections_to_remove:
                    connections.discard(connection)
                
                if not connections:
                    conversations_to_remove.append(conversation_id)
            
            for conversation_id in conversations_to_remove:
                del self.connections[conversation_id]


# Global SSE manager instance
sse_manager = SSEManager()


async def create_sse_stream(request: Request, conversation_id: str, workspace_id: Optional[str] = None):
    """Create an SSE stream for a conversation"""
    connection = await sse_manager.add_connection(conversation_id)
    
    async def event_stream():
        try:
            # Send initial connection confirmation
            yield f"data: {json.dumps({'type': 'connected', 'conversation_id': conversation_id, 'workspace_id': workspace_id, 'timestamp': datetime.now().isoformat()})}\n\n"
            
            while connection.connected:
                try:
                    # Check if client disconnected
                    is_disconnected = await request.is_disconnected()
                    if is_disconnected:
                        logger.warning(f"[SSE-Stream] Client disconnected detected for conversation {conversation_id}")
                        break
                    
                    # Wait for messages with timeout for heartbeat
                    message = await asyncio.wait_for(connection.queue.get(), timeout=30.0)
                    
                    # Check for shutdown message
                    if message.get("type") == "server_shutdown":
                        # Send shutdown message and close gracefully
                        logger.info(f"[SSE-Stream] Server shutdown message received for conversation {conversation_id}")
                        event_data = json.dumps(message)
                        yield f"data: {event_data}\n\n"
                        break
                    
                    # Format message as SSE
                    message_type = message.get("type", "unknown")
                    logger.debug(f"[SSE-Stream] Yielding message type '{message_type}' to client for conversation {conversation_id}")
                    event_data = json.dumps(message)
                    yield f"data: {event_data}\n\n"
                    logger.debug(f"[SSE-Stream] Successfully yielded message type '{message_type}' to client")
                    
                    # Re-check if client disconnected after yield (important for detecting drops)
                    is_disconnected_after = await request.is_disconnected()
                    if is_disconnected_after:
                        logger.warning(f"[SSE-Stream] Client disconnected AFTER yielding '{message_type}' for conversation {conversation_id}")
                        break
                    
                except asyncio.TimeoutError:
                    # Send heartbeat to keep connection alive
                    logger.debug(f"[SSE-Stream] Sending heartbeat for conversation {conversation_id}")
                    yield f"data: {json.dumps({'type': 'heartbeat', 'timestamp': datetime.now().isoformat()})}\n\n"
                
                except asyncio.CancelledError:
                    # Handle graceful cancellation
                    logger.info(f"[SSE-Stream] Stream cancelled for conversation {conversation_id}")
                    break
                
                except Exception as e:
                    logger.error(f"[SSE-Stream] Error in SSE stream for conversation {conversation_id}: {e}")
                    break
            
            # Exited while loop
            logger.debug(f"[SSE-Stream] Exited event loop for conversation {conversation_id}, connection.connected={connection.connected}")
        
        except Exception as e:
            logger.error(f"[SSE-Stream] Outer exception in SSE stream for conversation {conversation_id}: {e}", exc_info=True)
        
        finally:
            # Clean up connection
            await sse_manager.remove_connection(conversation_id, connection)
            logger.debug(f"[SSE-Stream] Stream closed for conversation {conversation_id}")
    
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
