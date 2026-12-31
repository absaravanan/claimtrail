from __future__ import annotations

from typing import Any, Callable

from langchain.agents.middleware import (
    AgentMiddleware,
    SummarizationMiddleware,
)
from langchain.messages import ToolMessage
from langgraph.errors import GraphInterrupt, NodeInterrupt


class HandleToolErrorsMiddleware(AgentMiddleware):
    name = "HandleToolErrors"

    def _get_tool_call_info(self, request):
        """Extract tool_call_id and name from ToolCallRequest."""
        tool_call = getattr(request, "tool_call", None)
        if tool_call and isinstance(tool_call, dict):
            return tool_call.get("id"), tool_call.get("name")
        return None, None

    def wrap_tool_call(
        self,
        request,
        handler: Callable[..., ToolMessage | Any],
    ) -> ToolMessage | Any:
        try:
            return handler(request)
        except (NodeInterrupt, GraphInterrupt):
            raise
        except Exception as exc:
            tool_call_id, tool_name = self._get_tool_call_info(request)
            if not tool_call_id:
                raise
            return ToolMessage(
                content=f"Tool error: {exc}",
                tool_call_id=tool_call_id,
                name=tool_name,
            )

    async def awrap_tool_call(
        self,
        request,
        handler: Callable[..., ToolMessage | Any],
    ) -> ToolMessage | Any:
        try:
            result = handler(request)
            if hasattr(result, "__await__"):
                return await result
            return result
        except (NodeInterrupt, GraphInterrupt):
            raise
        except Exception as exc:
            tool_call_id, tool_name = self._get_tool_call_info(request)
            if not tool_call_id:
                raise
            return ToolMessage(
                content=f"Tool error: {exc}",
                tool_call_id=tool_call_id,
                name=tool_name,
            )


class LoopEntryCompatibilityMiddleware(AgentMiddleware):
    name = "LoopEntryCompatibility"

    def after_model(self, state, runtime) -> dict[str, Any] | None:
        # LangChain 1.2.6 / LangGraph 1.0.7 can route back to the loop
        # entry after satisfied tool calls, but omit that destination
        # unless an after_model node exists.
        return None

    async def aafter_model(self, state, runtime) -> dict[str, Any] | None:
        return None


def build_default_agent_middleware(model) -> list[AgentMiddleware]:
    from services.research.middleware import ResearchTraceMiddleware
    return [
        ResearchTraceMiddleware(),
        HandleToolErrorsMiddleware(),
        SummarizationMiddleware(
            model=model,
            trigger=("tokens", 120000),
            keep=("messages", 30),
        ),
        LoopEntryCompatibilityMiddleware(),
    ]
