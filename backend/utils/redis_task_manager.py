import redis
import json
from typing import Optional


class RedisTaskManager:
    """
    A Redis-based task manager for tracking and controlling running tasks across multiple workers.
    """
    
    def __init__(self, redis_url: str = "redis://localhost:6379/0"):
        """
        Initialize the Redis task manager.
        
        Args:
            redis_url: The Redis connection URL
        """
        self.redis = redis.from_url(redis_url)
        self.task_key_prefix = "running_task:"
    
    def _get_task_key(self, trace_id: str) -> str:
        """
        Get the Redis key for a task.
        
        Args:
            trace_id: The trace ID of the task
            
        Returns:
            The Redis key for the task
        """
        return f"{self.task_key_prefix}{trace_id}"
    
    def register_task(self, trace_id: str, workspace_id: str, ttl: int = 3600) -> None:
        """
        Register a new running task.
        
        Args:
            trace_id: The trace ID of the task
            workspace_id: The workspace ID associated with the task
            ttl: Time to live in seconds (default: 1 hour)
        """
        task_data = {
            "trace_id": trace_id,
            "workspace_id": workspace_id,
            "active": True
        }
        self.redis.setex(
            self._get_task_key(trace_id),
            ttl,
            json.dumps(task_data)
        )
    
    def get_task(self, trace_id: str) -> Optional[dict]:
        """
        Get information about a task.
        
        Args:
            trace_id: The trace ID of the task
            
        Returns:
            Task information as a dictionary or None if not found
        """
        task_data = self.redis.get(self._get_task_key(trace_id))
        return json.loads(task_data) if task_data else None
    
    def is_task_active(self, trace_id: str) -> bool:
        """
        Check if a task is active.
        
        Args:
            trace_id: The trace ID of the task
            
        Returns:
            True if the task exists and is active, False otherwise
        """
        task_data = self.get_task(trace_id)
        return task_data is not None and task_data.get("active", False)
    
    def abort_task(self, trace_id: str) -> bool:
        """
        Mark a task as aborted.
        
        Args:
            trace_id: The trace ID of the task
            
        Returns:
            True if the task was successfully aborted, False otherwise
        """
        task_data = self.get_task(trace_id)
        if task_data:
            task_data["active"] = False
            # Update in Redis with the same TTL
            pipe = self.redis.pipeline()
            pipe.set(self._get_task_key(trace_id), json.dumps(task_data))
            # Get the remaining TTL of the key
            pipe.ttl(self._get_task_key(trace_id))
            results = pipe.execute()
            
            if results[1] > 0:  # If TTL > 0, set the TTL again
                self.redis.expire(self._get_task_key(trace_id), results[1])
            return True
        return False
    
    def delete_task(self, trace_id: str) -> bool:
        """
        Delete a task from Redis.
        
        Args:
            trace_id: The trace ID of the task
            
        Returns:
            True if the task was successfully deleted, False otherwise
        """
        return self.redis.delete(self._get_task_key(trace_id)) > 0
