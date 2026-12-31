from __future__ import annotations

from datetime import date

from services.skills import append_skill_prompt_section


def test_append_skill_prompt_section_includes_current_date() -> None:
    prompt = append_skill_prompt_section(
        "Base prompt",
        [],
        [],
        workspace_id="ws-1",
        user_id="user-1",
        request_id="req-1",
        conversation_id="conv-1",
        autonomy=3,
        current_agent_id="browser_agent",
    )

    assert f"- current_date: {date.today().isoformat()}" in prompt
    assert "- user_id: user-1" in prompt
    assert "- workspace_id: ws-1" in prompt
    assert "- autonomy: 3" in prompt
    assert "- autonomy_text: Balanced decision-making" in prompt
