import asyncio
from types import SimpleNamespace

from endpoints import agents as agents_endpoint


def test_handle_interrupts_suppresses_already_satisfied_browser_resume():
    state = agents_endpoint._ProcessCompletionState(
        browser_resume_request_id="req-123",
        browser_resume_session_id="conv-1--browser-file-a",
    )
    stream_state = {
        "__interrupt__": [
            SimpleNamespace(
                value={
                    "type": "message",
                    "role": "assistant",
                    "content": "The browser agent needs your input: OTP",
                    "additional_kwargs": {
                        "ui_components": {
                            "name": "dynamic_form",
                            "props": {
                                "resume": True,
                                "request_id": "req-123",
                                "session_id": "conv-1--browser-file-a",
                            },
                        }
                    },
                }
            )
        ]
    }

    handled = asyncio.run(
        agents_endpoint._handle_interrupts(
            state,
            stream_state,
            "conv-1",
            "resume-request-1",
        )
    )

    assert handled is False
    assert state.final_messages == []
    assert state.trace_events[-1]["event_type"] == "interrupt_suppressed"
