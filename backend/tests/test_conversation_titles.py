from langchain_core.messages import AIMessage, HumanMessage

from services.message_queue import message_queue_service


def test_build_conversation_title_prompt_messages_filters_history_and_adds_examples(
):
    build_messages = message_queue_service._build_conversation_title_prompt_messages
    prompt_messages = build_messages(
        conversation_messages=[
            {
                "type": "message",
                "role": "user",
                "content": "upload this file in the browser",
                "hidden": False,
            },
            {
                "type": "reasoning",
                "role": "assistant",
                "content": "thinking",
                "hidden": False,
            },
            {
                "type": "message",
                "role": "assistant",
                "content": "Sure, I can help with that.",
                "hidden": False,
            },
            {
                "type": "message",
                "role": "user",
                "content": "hidden context",
                "hidden": True,
            },
        ],
        recent_titles=[
            "Create browser upload plan",
            "Download browser report",
        ],
    )

    assert len(prompt_messages) == 3
    assert isinstance(prompt_messages[0], HumanMessage)
    assert (
        prompt_messages[0].content
        == "upload this file in the browser"
    )
    assert isinstance(prompt_messages[1], AIMessage)
    assert prompt_messages[1].content == "Sure, I can help with that."
    assert isinstance(prompt_messages[2], HumanMessage)
    assert (
        "Recent title examples from this workspace:"
        in prompt_messages[2].content
    )
    assert "- Create browser upload plan" in prompt_messages[2].content
    assert "- Download browser report" in prompt_messages[2].content
    assert (
        "Generate a concise title for this conversation."
        in prompt_messages[2].content
    )


def test_build_conversation_title_prompt_messages_returns_empty_without_visible_messages(
):
    build_messages = message_queue_service._build_conversation_title_prompt_messages
    prompt_messages = build_messages(
        conversation_messages=[
            {
                "type": "reasoning",
                "role": "assistant",
                "content": "thinking",
                "hidden": False,
            },
            {
                "type": "message",
                "role": "user",
                "content": "hidden context",
                "hidden": True,
            },
        ],
        recent_titles=[],
    )

    assert prompt_messages == []
