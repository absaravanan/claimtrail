from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.tools import tool

from agents.agent_middleware import build_default_agent_middleware
from endpoints.schemas import ContextSchema, StreamState


@tool
def dummy_tool() -> str:
    """Return a dummy value."""
    return "ok"


def test_default_agent_middleware_registers_loop_entry_destination():
    model = FakeMessagesListChatModel(responses=[])
    agent = create_agent(
        model=model,
        tools=[dummy_tool],
        system_prompt="test",
        state_schema=StreamState,
        middleware=build_default_agent_middleware(model),
        context_schema=ContextSchema,
        name="test_agent",
    )

    # Additional tracing middleware can own the outer loop entry/exit. Verify
    # the graph has a valid model-to-tools branch rather than one node name.
    branches = [b for group in agent.builder.branches.values() for name,b in group.items() if name == 'model_to_tools']
    assert branches
    assert any('ResearchTrace.before_model' in b.ends for b in branches)


def test_agent_completes_a_tool_roundtrip():
    from langchain_core.messages import AIMessage, HumanMessage
    class ToolModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs): return self
    model=ToolModel(responses=[AIMessage(content='',tool_calls=[{'name':'dummy_tool','args':{},'id':'call1'}]),AIMessage(content='done')])
    agent=create_agent(model=model,tools=[dummy_tool],middleware=build_default_agent_middleware(model),context_schema=ContextSchema)
    result=agent.invoke({'messages':[HumanMessage(content='test')]},context=ContextSchema(user_id='test',workspace_id='test'))
    assert result['messages'][-1].content=='done'
    assert any(getattr(m,'tool_call_id',None)=='call1' for m in result['messages'])
