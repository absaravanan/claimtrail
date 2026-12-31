import importlib
import json
import os
import sys
from types import SimpleNamespace

import pytest


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

bash_tool_module = importlib.import_module("agents.bash_tool")


def _fake_runtime(
    conversation_id: str | None,
    current_agent_id: str | None = None,
    current_agent_meta: dict | None = None,
):
    if conversation_id is None:
        return None
    return SimpleNamespace(
        context=SimpleNamespace(
            conversation_id=conversation_id,
            workspace_id="workspace-1",
            user_id="user-1",
            current_agent_id=current_agent_id,
            current_agent_meta=current_agent_meta or {},
        ),
    )


def _mock_conversation_root(monkeypatch, expected_root):
    monkeypatch.setattr(
        bash_tool_module,
        "conversation_root",
        lambda workspace_id, conversation_id: (
            expected_root if conversation_id else None
        ),
    )


def _mock_knowledge_roots(monkeypatch, roots=()):
    monkeypatch.setattr(
        bash_tool_module,
        "knowledge_search_roots",
        lambda workspace_id, user_id: tuple(roots),
    )


def _mock_shared_knowledge_root(monkeypatch, knowledge_root):
    monkeypatch.setattr(
        bash_tool_module,
        "AGENT_KNOWLEDGE_DIR",
        str(knowledge_root),
    )


def _mock_registered_agent_meta(monkeypatch, meta):
    registry_module = importlib.import_module("agents.registry")
    monkeypatch.setattr(
        registry_module,
        "get_registered_agent",
        lambda agent_id: SimpleNamespace(meta=dict(meta or {})),
    )


def test_allowed_roots_include_current_conversation(monkeypatch, tmp_path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    conversations_root.mkdir()
    conversation_root = conversations_root / "conv-1"
    conversation_root.mkdir()

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))

    assert allowed_roots == (
        workspace_root,
        conversation_root.resolve(),
        knowledge_root.resolve(),
    )


def test_validate_workspace_path_allows_current_conversation_file(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    conversation_root = conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)
    report_path = conversation_root / "report.zip"
    report_path.write_text("ok", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))
    resolved = bash_tool_module._validate_workspace_path(
        str(report_path),
        workspace_root,
        allow_missing=False,
        allowed_roots=allowed_roots,
    )

    assert resolved == report_path.resolve()


def test_validate_workspace_path_rejects_other_conversation(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    other_conversation_root = conversations_root / "conv-2"
    other_conversation_root.mkdir(parents=True)
    report_path = other_conversation_root / "report.zip"
    report_path.write_text("blocked", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(
        monkeypatch,
        (conversations_root / "conv-1").resolve(),
    )
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))
    with pytest.raises(
        ValueError,
        match="outside the workspace, conversation, or scoped knowledge roots",
    ):
        bash_tool_module._validate_workspace_path(
            str(report_path),
            workspace_root,
            allow_missing=False,
            allowed_roots=allowed_roots,
        )


def test_validate_parsed_command_allows_find_in_current_conversation(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    conversation_root = conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)
    (conversation_root / "error.zip").write_text("ok", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))
    pipelines = bash_tool_module._validate_parsed_command(
        f"find {conversation_root} -type f",
        workspace_root,
        allowed_roots,
    )

    assert pipelines[0].commands[0][:3] == [
        "find",
        str(conversation_root),
        "-type",
    ]


def test_validate_parsed_command_allows_printf(monkeypatch, tmp_path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(None)
    pipelines = bash_tool_module._validate_parsed_command(
        "printf '%s' hello",
        workspace_root,
        allowed_roots,
    )

    assert pipelines[0].commands[0] == ["printf", "%s", "hello"]


def test_resolve_working_directory_allows_current_conversation(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    conversation_root = conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))
    resolved = bash_tool_module._resolve_working_directory(
        str(conversation_root),
        allowed_roots,
    )

    assert resolved == conversation_root.resolve()


def test_allowed_roots_include_workspace_conversations_root_for_template_agent(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    workspace_conversations_root = conversations_root / "workspace-1"
    conversation_root = workspace_conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(
        _fake_runtime(
            "conv-1",
            current_agent_meta={
                "bash_tool_allow_workspace_conversations_root": True,
            },
        )
    )

    assert allowed_roots == (
        workspace_root,
        conversation_root.resolve(),
        workspace_conversations_root.resolve(),
        knowledge_root.resolve(),
    )


def test_resolve_working_directory_allows_sibling_conversation(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    workspace_conversations_root = conversations_root / "workspace-1"
    current_conversation_root = workspace_conversations_root / "conv-1"
    sibling_conversation_root = workspace_conversations_root / "conv-2"
    current_conversation_root.mkdir(parents=True)
    sibling_conversation_root.mkdir(parents=True)

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, current_conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(
        _fake_runtime(
            "conv-1",
            current_agent_meta={
                "bash_tool_allow_workspace_conversations_root": True,
            },
        )
    )
    resolved = bash_tool_module._resolve_working_directory(
        str(sibling_conversation_root),
        allowed_roots,
    )

    assert resolved == sibling_conversation_root.resolve()


def test_allowed_roots_fall_back_to_registry_agent_meta(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    workspace_conversations_root = conversations_root / "workspace-1"
    conversation_root = workspace_conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)
    _mock_registered_agent_meta(
        monkeypatch,
        {"bash_tool_allow_workspace_conversations_root": True},
    )

    allowed_roots = bash_tool_module._allowed_roots(
        _fake_runtime(
            "conv-1",
            current_agent_id="background_helper_agent",
            current_agent_meta={},
        )
    )

    assert workspace_conversations_root.resolve() in allowed_roots


def test_allowed_roots_include_configured_repository_root(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    repo_root = tmp_path / "company-repositories"
    repo_root.mkdir()

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(
        bash_tool_module,
        "REPOSITORY_ROOT",
        str(repo_root),
    )
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())

    allowed_roots = bash_tool_module._allowed_roots(None)

    assert allowed_roots == (
        workspace_root,
        repo_root.resolve(),
        knowledge_root.resolve(),
    )


def test_allowed_roots_ignore_missing_configured_repository_root(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    missing_repo_root = tmp_path / "missing-company-repositories"

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(
        bash_tool_module,
        "REPOSITORY_ROOT",
        str(missing_repo_root),
    )
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())

    allowed_roots = bash_tool_module._allowed_roots(None)

    assert allowed_roots == (
        workspace_root,
        knowledge_root.resolve(),
    )


def test_resolve_working_directory_allows_configured_repository_root(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    repo_root = tmp_path / "company-repositories"
    target_repo = repo_root / "claimtrail"
    target_repo.mkdir(parents=True)

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(
        bash_tool_module,
        "REPOSITORY_ROOT",
        str(repo_root),
    )
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())

    allowed_roots = bash_tool_module._allowed_roots(None)
    resolved = bash_tool_module._resolve_working_directory(
        str(target_repo),
        allowed_roots,
    )

    assert resolved == target_repo.resolve()


def test_resolve_working_directory_allows_shared_knowledge_root(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(None)
    resolved = bash_tool_module._resolve_working_directory(
        str(knowledge_root),
        allowed_roots,
    )

    assert resolved == knowledge_root.resolve()


def test_validate_workspace_path_allows_shared_knowledge_file(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    entry_path = knowledge_root / "global" / "skills" / "entry.md"
    entry_path.parent.mkdir(parents=True)
    entry_path.write_text("ok", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(None)
    resolved = bash_tool_module._validate_workspace_path(
        str(entry_path),
        workspace_root,
        allow_missing=False,
        allowed_roots=allowed_roots,
    )

    assert resolved == entry_path.resolve()


def test_validate_parsed_command_allows_readonly_git_for_bug_report_agent(
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    target_repo = workspace_root / "claimtrail"
    target_repo.mkdir()
    target_file = target_repo / "backend.py"
    target_file.write_text("print('ok')\n", encoding="utf-8")

    pipelines = bash_tool_module._validate_parsed_command(
        "git blame ./backend.py",
        target_repo,
        (workspace_root,),
        current_agent_id="bug_report_agent",
    )

    assert pipelines[0].commands == [["git", "blame", "./backend.py"]]


def test_validate_parsed_command_allows_git_log_for_bug_report_agent(
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    target_repo = workspace_root / "claimtrail"
    target_repo.mkdir()

    pipelines = bash_tool_module._validate_parsed_command(
        "git log -- backend.py",
        target_repo,
        (workspace_root,),
        current_agent_id="bug_report_agent",
    )

    assert pipelines[0].commands == [["git", "log", "--", "backend.py"]]


def test_validate_parsed_command_blocks_git_for_other_agents(tmp_path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    target_repo = workspace_root / "claimtrail"
    target_repo.mkdir()

    with pytest.raises(ValueError, match="command `git` is blocked by policy"):
        bash_tool_module._validate_parsed_command(
            "git log",
            target_repo,
            (workspace_root,),
            current_agent_id="supervisor",
        )


def test_validate_parsed_command_blocks_mutating_git_for_bug_report_agent(
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    target_repo = workspace_root / "claimtrail"
    target_repo.mkdir()

    with pytest.raises(ValueError, match="`git commit` is blocked by policy"):
        bash_tool_module._validate_parsed_command(
            "git commit -m test",
            target_repo,
            (workspace_root,),
            current_agent_id="bug_report_agent",
        )


def test_validate_parsed_command_blocks_git_paths_outside_allowed_roots(
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    target_repo = workspace_root / "claimtrail"
    target_repo.mkdir()
    outside_path = workspace_root / "outside.py"
    outside_path.write_text("print('blocked')\n", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="parent-directory traversal is not allowed",
    ):
        bash_tool_module._validate_parsed_command(
            "git blame ../outside.py",
            target_repo,
            (target_repo.resolve(),),
            current_agent_id="bug_report_agent",
        )


def test_validate_parsed_command_allows_cp_overwrite_for_template_agent(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    workspace_conversations_root = conversations_root / "workspace-1"
    current_conversation_root = workspace_conversations_root / "conv-1"
    sibling_conversation_root = workspace_conversations_root / "conv-2"
    current_conversation_root.mkdir(parents=True)
    sibling_conversation_root.mkdir(parents=True)
    source = sibling_conversation_root / "source.xls"
    target = current_conversation_root / "Tshirt.xlsm"
    source.write_text("source", encoding="utf-8")
    target.write_text("existing", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, current_conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(
        _fake_runtime(
            "conv-1",
            current_agent_meta={
                "bash_tool_allow_workspace_conversations_root": True,
                "bash_tool_allow_cp_overwrite_existing_file": True,
            },
        )
    )
    pipelines = bash_tool_module._validate_parsed_command(
        f"cp -f {source} {target}",
        current_conversation_root,
        allowed_roots,
        current_agent_meta={
            "bash_tool_allow_cp_overwrite_existing_file": True,
        },
    )

    assert pipelines[0].commands == [["cp", "-f", str(source), str(target)]]


def test_validate_parsed_command_blocks_cp_overwrite_for_other_agents(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    conversation_root = conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)
    source = conversation_root / "source.xls"
    target = conversation_root / "Tshirt.xlsm"
    source.write_text("source", encoding="utf-8")
    target.write_text("existing", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))
    with pytest.raises(
        ValueError,
        match="refusing to overwrite existing target",
    ):
        bash_tool_module._validate_parsed_command(
            f"cp {source} {target}",
            conversation_root,
            allowed_roots,
        )


def test_validate_parsed_command_blocks_cp_force_flag_without_meta(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    conversation_root = conversations_root / "conv-1"
    conversation_root.mkdir(parents=True)
    source = conversation_root / "source.xls"
    target = conversation_root / "target.xls"
    source.write_text("source", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)

    allowed_roots = bash_tool_module._allowed_roots(_fake_runtime("conv-1"))
    with pytest.raises(ValueError, match="`cp` force flags are blocked"):
        bash_tool_module._validate_parsed_command(
            f"cp -f {source} {target}",
            conversation_root,
            allowed_roots,
        )


def test_validate_parsed_command_allows_cp_force_with_registry_meta(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()
    conversations_root = tmp_path / "conversations"
    workspace_conversations_root = conversations_root / "workspace-1"
    current_conversation_root = workspace_conversations_root / "conv-1"
    sibling_conversation_root = workspace_conversations_root / "conv-2"
    current_conversation_root.mkdir(parents=True)
    sibling_conversation_root.mkdir(parents=True)
    source = sibling_conversation_root / "source.xls"
    target = current_conversation_root / "Tshirt.xlsm"
    source.write_text("source", encoding="utf-8")
    target.write_text("existing", encoding="utf-8")

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_conversation_root(monkeypatch, current_conversation_root.resolve())
    _mock_knowledge_roots(monkeypatch)
    _mock_registered_agent_meta(
        monkeypatch,
        {
            "bash_tool_allow_workspace_conversations_root": True,
            "bash_tool_allow_cp_overwrite_existing_file": True,
        },
    )

    allowed_roots = bash_tool_module._allowed_roots(
        _fake_runtime(
            "conv-1",
            current_agent_id="background_helper_agent",
            current_agent_meta={},
        )
    )
    pipelines = bash_tool_module._validate_parsed_command(
        f"cp -f {source} {target}",
        current_conversation_root,
        allowed_roots,
        current_agent_meta={
            "bash_tool_allow_cp_overwrite_existing_file": True,
        },
    )

    assert pipelines[0].commands == [["cp", "-f", str(source), str(target)]]


def test_normalize_command_chains_multiline_commands_with_and():
    normalized = bash_tool_module._normalize_command(
        "pwd\nls ./backend\nprintf '%s' ok"
    )

    assert normalized == "pwd && ls ./backend && printf '%s' ok"


def test_normalize_command_preserves_line_continuations_and_operators():
    normalized = bash_tool_module._normalize_command(
        "printf '%s' hello \\\n| wc -c\n> counts.txt"
    )

    assert normalized == "printf '%s' hello | wc -c > counts.txt"


def test_bash_tool_returns_normalized_command_for_multiline_input(
    monkeypatch,
    tmp_path,
):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    knowledge_root = tmp_path / "knowledge"
    knowledge_root.mkdir()

    monkeypatch.setattr(bash_tool_module, "WORKSPACE_ROOT", workspace_root)
    _mock_shared_knowledge_root(monkeypatch, knowledge_root)
    monkeypatch.setattr(bash_tool_module, "REPOSITORY_ROOT", "")
    monkeypatch.setattr(bash_tool_module, "EXTRA_BASH_ALLOWED_ROOTS", ())
    _mock_knowledge_roots(monkeypatch)

    result = bash_tool_module.bash_tool.invoke(
        {
            "command": "pwd\npwd",
            "working_directory": str(workspace_root),
            "timeout_seconds": 5,
        }
    )

    payload = json.loads(result)
    assert payload["normalized_command"] == "pwd && pwd"
    assert payload["exit_code"] == 0
