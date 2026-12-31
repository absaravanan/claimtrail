import pytest

from services.resume_utils import (
    build_resume_command,
    is_resume_request,
    normalize_resume_text,
)


class _FakeAsyncClient:
    async def aclose(self):
        return None




@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_is_resume_request_accepts_explicit_resume_without_values():
    assert is_resume_request(True, None) is True
    assert is_resume_request(False, None) is False


def test_normalize_resume_text_filters_generic_placeholder():
    assert normalize_resume_text("  Component submitted.  ") is None
    assert (
        normalize_resume_text("Store created successfully.")
        == "Store created successfully."
    )


def test_build_resume_command_keeps_meaningful_resume_text_out_of_graph_messages():
    command = build_resume_command(
        {"approved": True},
        "Store created successfully.",
    )

    assert command.resume == {"approved": True}
    assert command.update is None


def test_build_resume_command_skips_placeholder_text():
    command = build_resume_command({"approved": True}, "Component submitted.")

    assert command.resume == {"approved": True}
    assert command.update is None


def test_build_resume_command_never_injects_human_message():
    payload = build_browser_resume_ack(
        session_id="conv-1--browser-file-a",
        request_id="req-123",
    )
    command = build_resume_command(
        payload,
        'User clicked "Submit" on form "File details required for browser task"',
    )

    assert command.resume == payload
    assert command.update is None














