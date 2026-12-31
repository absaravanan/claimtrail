from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from langchain.tools import ToolRuntime
from langchain_core.tools import InjectedToolArg, tool
from pydantic import BaseModel, Field
from services.knowledge_mirror import conversation_root, knowledge_search_roots
from settings import (
    AGENT_KNOWLEDGE_DIR,
    EXTRA_BASH_ALLOWED_ROOTS,
    REPOSITORY_ROOT,
)

logger = logging.getLogger(__name__)

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TIMEOUT_SECONDS = 10
MAX_TIMEOUT_SECONDS = 30
MAX_OUTPUT_CHARS = 12000
MAX_COMMAND_LENGTH = 4000
MAX_CHAINED_SEGMENTS = 8
MAX_PIPELINE_STAGES = 6
BUG_REPORT_AGENT_ID = "bug_report_agent"
BASH_ALLOW_WORKSPACE_CONVERSATIONS_ROOT = (
    "bash_tool_allow_workspace_conversations_root"
)
BASH_ALLOW_CP_OVERWRITE_EXISTING_FILE = (
    "bash_tool_allow_cp_overwrite_existing_file"
)

DEFAULT_ALLOWED_COMMANDS = {
    "basename",
    "cat",
    "cp",
    "cut",
    "dirname",
    "du",
    "echo",
    "env",
    "file",
    "find",
    "grep",
    "head",
    "ls",
    "mkdir",
    "mv",
    "printf",
    "pwd",
    "realpath",
    "rg",
    "sed",
    "sort",
    "stat",
    "tail",
    "test",
    "touch",
    "tr",
    "uniq",
    "wc",
}

DEFAULT_BLOCKED_COMMANDS = {
    "apt",
    "apt-get",
    "bash",
    "brew",
    "chmod",
    "chown",
    "curl",
    "dnf",
    "git",
    "kill",
    "kubectl",
    "make",
    "node",
    "npm",
    "pip",
    "pip3",
    "pnpm",
    "poetry",
    "python",
    "python3",
    "rm",
    "rmdir",
    "scp",
    "ssh",
    "sudo",
    "systemctl",
    "wget",
    "yarn",
}

BUG_REPORT_ALLOWED_COMMANDS = DEFAULT_ALLOWED_COMMANDS | {"git"}
BUG_REPORT_BLOCKED_COMMANDS = DEFAULT_BLOCKED_COMMANDS - {"git"}
BUG_REPORT_ALLOWED_GIT_SUBCOMMANDS = frozenset(
    {"blame", "log", "rev-parse", "shortlog", "show"}
)
BUG_REPORT_BLOCKED_GIT_SUBCOMMANDS = frozenset(
    {
        "add",
        "am",
        "apply",
        "bisect",
        "branch",
        "checkout",
        "cherry-pick",
        "clean",
        "clone",
        "commit",
        "fetch",
        "init",
        "merge",
        "mv",
        "pull",
        "push",
        "rebase",
        "reset",
        "restore",
        "revert",
        "rm",
        "stash",
        "switch",
        "tag",
        "worktree",
    }
)
BLOCKED_GIT_GLOBAL_OPTIONS = frozenset(
    {"-C", "--config-env", "--git-dir", "--work-tree", "-c"}
)

DISALLOWED_OPERATOR_TOKENS = {";", "||", "&", "<", "<<", "<<<"}
BLOCKED_COMMAND_PATTERNS = (
    "rm -rf /",
    "mkfs",
    ":(){:|:&};:",
    "shutdown",
    "reboot",
)

SED_SUBSTITUTE_RE = re.compile(
    r"^\s*(\d+(,\d+)?)?s(?P<delim>[^\w\s\\]).*(?P=delim).*(?P=delim)"
    r"[0-9gIp]*\s*$"
)
CONTROL_CHARACTER_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
LINE_ENDS_WITH_OPERATOR_RE = re.compile(r"(?:\||&&|>>|>)\s*$")
LINE_STARTS_WITH_OPERATOR_RE = re.compile(r"^(?:\||&&|>>|>)(?:\s|$)")


@dataclass
class PipelineSpec:
    commands: list[list[str]]
    redirect_op: str | None = None
    redirect_target: str | None = None


class BashToolInput(BaseModel):
    command: str = Field(
        ...,
        description=(
            "A shell-like command string to run inside the repository "
            "workspace, current conversation directory, or centralized "
            "agent data knowledge roots. Supports guarded use of pipes, &&, "
            "globbing, and limited editing commands."
        ),
    )
    working_directory: str = Field(
        default=".",
        description=(
            "Directory to run in. Must resolve inside the repository "
            "workspace, current conversation directory, or centralized "
            "agent data knowledge roots."
        ),
    )
    timeout_seconds: int = Field(
        default=DEFAULT_TIMEOUT_SECONDS,
        ge=1,
        le=MAX_TIMEOUT_SECONDS,
        description="Execution timeout in seconds.",
    )


def _conversation_root(runtime: ToolRuntime | None) -> Path | None:
    if not runtime or not getattr(runtime, "context", None):
        return None

    workspace_id = getattr(runtime.context, "workspace_id", None)
    conversation_id = getattr(runtime.context, "conversation_id", None)
    return conversation_root(workspace_id, conversation_id)


def _current_agent_id(runtime: ToolRuntime | None) -> str | None:
    if not runtime or not getattr(runtime, "context", None):
        return None
    return getattr(runtime.context, "current_agent_id", None)


def _current_agent_meta(runtime: ToolRuntime | None) -> dict[str, object]:
    if not runtime or not getattr(runtime, "context", None):
        return {}
    meta = getattr(runtime.context, "current_agent_meta", None)
    if isinstance(meta, dict) and meta:
        return meta
    agent_id = getattr(runtime.context, "current_agent_id", None)
    if not agent_id:
        return {}
    try:
        from agents.registry import get_registered_agent

        return dict(get_registered_agent(agent_id).meta or {})
    except Exception:
        logger.debug(
            "Failed to resolve registry metadata for agent %s",
            agent_id,
            exc_info=True,
        )
    return {}


def _agent_meta_enabled(agent_meta: dict[str, object], key: str) -> bool:
    return bool(agent_meta.get(key))


def _workspace_conversations_root(runtime: ToolRuntime | None) -> Path | None:
    agent_meta = _current_agent_meta(runtime)
    if not _agent_meta_enabled(
        agent_meta,
        BASH_ALLOW_WORKSPACE_CONVERSATIONS_ROOT,
    ):
        return None
    if not runtime or not getattr(runtime, "context", None):
        return None

    workspace_id = getattr(runtime.context, "workspace_id", None)
    if not workspace_id:
        return None
    # Allow this agent to access sibling conversation folders inside the same
    # workspace because browser-session artifacts and the user input file can
    # live in different conversation directories under the shared workspace.
    return conversation_root(workspace_id, "_workspace_root_marker_").parent


def _configured_allowed_roots() -> tuple[Path, ...]:
    configured_paths: list[Path] = []
    for raw_path in (REPOSITORY_ROOT, *EXTRA_BASH_ALLOWED_ROOTS):
        if not raw_path:
            continue
        candidate = Path(raw_path).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.exists() and resolved.is_dir():
            configured_paths.append(resolved)
    return tuple(configured_paths)


def _knowledge_allowed_roots(runtime: ToolRuntime | None) -> tuple[Path, ...]:
    roots: list[Path] = []
    shared_knowledge_root = Path(AGENT_KNOWLEDGE_DIR).expanduser().resolve()
    roots.append(shared_knowledge_root)
    if runtime and getattr(runtime, "context", None):
        roots.extend(
            knowledge_search_roots(
                getattr(runtime.context, "workspace_id", None),
                getattr(runtime.context, "user_id", None),
            )
        )
    return tuple(roots)


def _allowed_roots(runtime: ToolRuntime | None) -> tuple[Path, ...]:
    roots = [WORKSPACE_ROOT]
    roots.extend(_configured_allowed_roots())
    conversation_root = _conversation_root(runtime)
    if conversation_root is not None:
        roots.append(conversation_root)
    workspace_conversations_root = _workspace_conversations_root(runtime)
    if workspace_conversations_root is not None:
        roots.append(workspace_conversations_root)
    roots.extend(_knowledge_allowed_roots(runtime))
    deduped_roots = list(dict.fromkeys(roots))
    return tuple(deduped_roots)


def _is_within_allowed_roots(
    path: Path,
    allowed_roots: tuple[Path, ...],
) -> bool:
    return any(
        path == root or root in path.parents
        for root in allowed_roots
    )


def _allowed_roots_description(allowed_roots: tuple[Path, ...]) -> str:
    return ", ".join(str(root) for root in allowed_roots)


def _resolve_working_directory(
    working_directory: str,
    allowed_roots: tuple[Path, ...],
) -> Path:
    candidate = Path(working_directory)
    if not candidate.is_absolute():
        candidate = (WORKSPACE_ROOT / candidate).resolve()
    else:
        candidate = candidate.resolve()

    if not _is_within_allowed_roots(candidate, allowed_roots):
        raise ValueError(
            "working_directory must stay inside one of: "
            f"{_allowed_roots_description(allowed_roots)}; got: {candidate}"
        )
    if not candidate.exists():
        raise ValueError(f"working_directory does not exist: {candidate}")
    if not candidate.is_dir():
        raise ValueError(f"working_directory must be a directory: {candidate}")
    return candidate


def _tokenize_command(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|&><;")
    lexer.commenters = ""
    lexer.whitespace_split = True
    return list(lexer)


def _validate_command_text(command: str) -> None:
    stripped = command.strip()
    if not stripped:
        raise ValueError("command is required")
    if len(stripped) > MAX_COMMAND_LENGTH:
        raise ValueError(
            f"command is too long: {len(stripped)} > {MAX_COMMAND_LENGTH}"
        )
    if CONTROL_CHARACTER_RE.search(stripped):
        raise ValueError("control characters are blocked")

    lowered = stripped.lower()
    for pattern in BLOCKED_COMMAND_PATTERNS:
        if pattern in lowered:
            raise ValueError(f"command contains blocked pattern: {pattern}")
    if "$(" in stripped or "${" in stripped or "`" in stripped:
        raise ValueError("command substitution is blocked")


def _ends_with_shell_operator(line: str) -> bool:
    return bool(LINE_ENDS_WITH_OPERATOR_RE.search(line))


def _starts_with_shell_operator(line: str) -> bool:
    return bool(LINE_STARTS_WITH_OPERATOR_RE.match(line))


def _normalize_command(command: str) -> str:
    _validate_command_text(command)
    normalized_lines = (
        command.strip().replace("\r\n", "\n").replace("\r", "\n")
    )
    lines = [
        line.strip() for line in normalized_lines.split("\n") if line.strip()
    ]
    if not lines:
        raise ValueError("command is required")

    normalized = lines[0]
    for line in lines[1:]:
        if normalized.endswith("\\"):
            normalized = normalized[:-1].rstrip() + " " + line
            continue
        if _ends_with_shell_operator(
            normalized
        ) or _starts_with_shell_operator(line):
            normalized += " " + line
            continue
        normalized += f" && {line}"
    return normalized


def _command_policy(
    current_agent_id: str | None,
) -> tuple[set[str], set[str]]:
    if current_agent_id == BUG_REPORT_AGENT_ID:
        return BUG_REPORT_ALLOWED_COMMANDS, BUG_REPORT_BLOCKED_COMMANDS
    return DEFAULT_ALLOWED_COMMANDS, DEFAULT_BLOCKED_COMMANDS


def _validate_executable(
    executable: str,
    current_agent_id: str | None = None,
) -> None:
    if "/" in executable:
        raise ValueError("executable must be a bare command name")
    allowed_commands, blocked_commands = _command_policy(current_agent_id)
    if executable in blocked_commands:
        raise ValueError(f"command `{executable}` is blocked by policy")
    if executable not in allowed_commands:
        allowed = ", ".join(sorted(allowed_commands))
        raise ValueError(
            "command "
            f"`{executable}` is not allowed. Allowed commands: {allowed}"
        )


def _validate_common_token(token: str) -> None:
    if not token:
        raise ValueError("empty tokens are not allowed")
    if "\x00" in token or "\n" in token or "\r" in token:
        raise ValueError("tokens must not contain control characters")
    if token.startswith("~"):
        raise ValueError("home-directory shortcuts are not allowed")
    if "://" in token:
        raise ValueError("network-style tokens are not allowed")


def _validate_workspace_path(
    token: str,
    cwd: Path,
    *,
    allow_missing: bool,
    allowed_roots: tuple[Path, ...],
) -> Path:
    _validate_common_token(token)
    path = Path(token)
    if ".." in path.parts:
        raise ValueError("parent-directory traversal is not allowed")

    if path.is_absolute():
        resolved = path.resolve()
    else:
        resolved = (cwd / path).resolve()

    if not _is_within_allowed_roots(resolved, allowed_roots):
        raise ValueError(
            "path is outside the workspace, conversation, or scoped "
            "knowledge roots: "
            f"{token}"
        )

    if not allow_missing and not resolved.exists():
        raise ValueError(f"path does not exist: {token}")
    return resolved


def _looks_like_path_reference(token: str) -> bool:
    return (
        token in {".", ".."}
        or token.startswith(".")
        or "/" in token
        or "*" in token
        or "?" in token
        or "[" in token
    )


def _non_option_args(tokens: list[str]) -> list[str]:
    return [token for token in tokens if not token.startswith("-")]


def _validate_find_stage(
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
) -> None:
    blocked_tokens = {"-delete", "-exec", "-execdir", "-ok", "-okdir"}
    for token in argv[1:]:
        if token in blocked_tokens:
            raise ValueError(f"`find {token}` is blocked by policy")

    if len(argv) > 1 and not argv[1].startswith("-"):
        _validate_workspace_path(
            argv[1],
            cwd,
            allow_missing=False,
            allowed_roots=allowed_roots,
        )


def _validate_copy_move_stage(
    executable: str,
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
    *,
    current_agent_id: str | None = None,
    current_agent_meta: dict[str, object] | None = None,
) -> None:
    allow_target_overwrite = (
        executable == "cp"
        and _agent_meta_enabled(
            current_agent_meta or {},
            BASH_ALLOW_CP_OVERWRITE_EXISTING_FILE,
        )
    )
    for token in argv[1:]:
        if token in {"-f", "--force"}:
            if not allow_target_overwrite:
                raise ValueError(f"`{executable}` force flags are blocked")

    paths = _non_option_args(argv[1:])
    if len(paths) != 2:
        raise ValueError(
            f"`{executable}` must use exactly one source and one target"
        )

    source = _validate_workspace_path(
        paths[0],
        cwd,
        allow_missing=False,
        allowed_roots=allowed_roots,
    )
    target = _validate_workspace_path(
        paths[1],
        cwd,
        allow_missing=True,
        allowed_roots=allowed_roots,
    )
    if source in allowed_roots:
        raise ValueError(
            "moving or copying an allowed root directory is blocked"
        )
    if target.exists():
        if not (allow_target_overwrite and target.is_file()):
            raise ValueError(
                f"refusing to overwrite existing target: {paths[1]}"
            )


def _validate_mkdir_stage(
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
) -> None:
    paths = _non_option_args(argv[1:])
    if not paths:
        raise ValueError("`mkdir` requires at least one path")
    for token in paths:
        _validate_workspace_path(
            token,
            cwd,
            allow_missing=True,
            allowed_roots=allowed_roots,
        )


def _validate_touch_stage(
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
) -> None:
    paths = _non_option_args(argv[1:])
    if not paths:
        raise ValueError("`touch` requires at least one path")
    for token in paths:
        _validate_workspace_path(
            token,
            cwd,
            allow_missing=True,
            allowed_roots=allowed_roots,
        )


def _validate_sed_script(script: str) -> None:
    if not SED_SUBSTITUTE_RE.match(script):
        raise ValueError(
            "sed only supports substitution scripts such as "
            "`sed -i 's/old/new/g' file`"
        )


def _validate_sed_stage(
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
) -> None:
    script = None
    file_tokens: list[str] = []
    i = 1
    while i < len(argv):
        token = argv[i]
        if token == "-f" or token.startswith("-f"):
            raise ValueError("sed script files are blocked")
        if token == "-i":
            i += 1
            continue
        if token.startswith("-i") and token != "-i":
            raise ValueError("sed backup-file variants are blocked")
        if token == "-e":
            if i + 1 >= len(argv):
                raise ValueError("sed -e requires a script")
            if script is not None:
                raise ValueError("only one sed script is allowed")
            script = argv[i + 1]
            i += 2
            continue
        if script is None and token.startswith("-"):
            i += 1
            continue
        if script is None:
            script = token
        else:
            file_tokens.append(token)
        i += 1

    if script is None:
        raise ValueError("sed requires a script")
    _validate_sed_script(script)
    for token in file_tokens:
        _validate_workspace_path(
            token,
            cwd,
            allow_missing=False,
            allowed_roots=allowed_roots,
        )


def _validate_git_stage(
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
) -> None:
    if len(argv) < 2:
        raise ValueError("`git` requires a subcommand")

    subcommand = argv[1]
    if subcommand.startswith("-"):
        raise ValueError("git global options are blocked")
    if subcommand in BUG_REPORT_BLOCKED_GIT_SUBCOMMANDS:
        raise ValueError(f"`git {subcommand}` is blocked by policy")
    if subcommand not in BUG_REPORT_ALLOWED_GIT_SUBCOMMANDS:
        allowed = ", ".join(sorted(BUG_REPORT_ALLOWED_GIT_SUBCOMMANDS))
        raise ValueError(
            "`git "
            f"{subcommand}` is not allowed. Allowed git subcommands: "
            f"{allowed}"
        )

    for token in argv[2:]:
        if token.startswith("--git-dir=") or token.startswith("--work-tree="):
            raise ValueError("git repository override flags are blocked")
        if token in BLOCKED_GIT_GLOBAL_OPTIONS:
            raise ValueError(f"git option `{token}` is blocked by policy")
        if token == "--" or token.startswith("-") or ":" in token:
            continue
        if _looks_like_path_reference(token):
            _validate_workspace_path(
                token,
                cwd,
                allow_missing=False,
                allowed_roots=allowed_roots,
            )


def _validate_stage(
    argv: list[str],
    cwd: Path,
    allowed_roots: tuple[Path, ...],
    current_agent_id: str | None = None,
    current_agent_meta: dict[str, object] | None = None,
) -> None:
    if not argv:
        raise ValueError("empty command stage is not allowed")

    executable = argv[0]
    _validate_executable(executable, current_agent_id=current_agent_id)
    for token in argv[1:]:
        _validate_common_token(token)

    if executable == "git":
        _validate_git_stage(argv, cwd, allowed_roots)
        return
    if executable == "find":
        _validate_find_stage(argv, cwd, allowed_roots)
        return
    if executable in {"cp", "mv"}:
        _validate_copy_move_stage(
            executable,
            argv,
            cwd,
            allowed_roots,
            current_agent_id=current_agent_id,
            current_agent_meta=current_agent_meta,
        )
        return
    if executable == "mkdir":
        _validate_mkdir_stage(argv, cwd, allowed_roots)
        return
    if executable == "touch":
        _validate_touch_stage(argv, cwd, allowed_roots)
        return
    if executable == "sed":
        _validate_sed_stage(argv, cwd, allowed_roots)
        return

    for token in argv[1:]:
        if token.startswith("-"):
            continue
        if _looks_like_path_reference(token):
            _validate_workspace_path(
                token,
                cwd,
                allow_missing=True,
                allowed_roots=allowed_roots,
            )


def _parse_pipelines(tokens: list[str]) -> list[PipelineSpec]:
    pipelines: list[PipelineSpec] = []
    current_pipeline: list[list[str]] = []
    current_stage: list[str] = []
    redirect_op: str | None = None
    redirect_target: str | None = None
    i = 0

    while i < len(tokens):
        token = tokens[i]

        if token in DISALLOWED_OPERATOR_TOKENS:
            raise ValueError(f"operator `{token}` is blocked")

        if token in {">", ">>"}:
            if not current_stage and not current_pipeline:
                raise ValueError("redirection requires a preceding command")
            if redirect_target is not None:
                raise ValueError("only one output redirection is allowed")
            if i + 1 >= len(tokens):
                raise ValueError("redirection requires a target path")
            redirect_op = token
            redirect_target = tokens[i + 1]
            i += 2
            continue

        if token == "|":
            if redirect_target is not None:
                raise ValueError("redirection must be final in a pipeline")
            if not current_stage:
                raise ValueError("pipe requires a command before it")
            current_pipeline.append(current_stage)
            current_stage = []
            i += 1
            continue

        if token == "&&":
            if not current_stage:
                raise ValueError("&& requires a command before it")
            current_pipeline.append(current_stage)
            pipelines.append(
                PipelineSpec(
                    commands=current_pipeline,
                    redirect_op=redirect_op,
                    redirect_target=redirect_target,
                )
            )
            current_pipeline = []
            current_stage = []
            redirect_op = None
            redirect_target = None
            i += 1
            continue

        if redirect_target is not None:
            raise ValueError("redirection target must be the final token")

        current_stage.append(token)
        i += 1

    if not current_stage:
        raise ValueError("command cannot end with an operator")

    current_pipeline.append(current_stage)
    pipelines.append(
        PipelineSpec(
            commands=current_pipeline,
            redirect_op=redirect_op,
            redirect_target=redirect_target,
        )
    )
    return pipelines


def _validate_parsed_command(
    command: str,
    cwd: Path,
    allowed_roots: tuple[Path, ...],
    current_agent_id: str | None = None,
    current_agent_meta: dict[str, object] | None = None,
) -> list[PipelineSpec]:
    normalized_command = _normalize_command(command)
    tokens = _tokenize_command(normalized_command)
    if not tokens:
        raise ValueError("command is required")

    pipelines = _parse_pipelines(tokens)
    if len(pipelines) > MAX_CHAINED_SEGMENTS:
        raise ValueError(
            f"too many chained segments: {len(pipelines)} > "
            f"{MAX_CHAINED_SEGMENTS}"
        )

    for pipeline in pipelines:
        if len(pipeline.commands) > MAX_PIPELINE_STAGES:
            raise ValueError(
                f"too many pipeline stages: {len(pipeline.commands)} > "
                f"{MAX_PIPELINE_STAGES}"
            )
        for argv in pipeline.commands:
            _validate_stage(
                argv,
                cwd,
                allowed_roots,
                current_agent_id=current_agent_id,
                current_agent_meta=current_agent_meta,
            )
        if pipeline.redirect_target is not None:
            _validate_workspace_path(
                pipeline.redirect_target,
                cwd,
                allow_missing=True,
                allowed_roots=allowed_roots,
            )
    return pipelines


def _truncate_output(value: str) -> str:
    if len(value) <= MAX_OUTPUT_CHARS:
        return value
    return value[:MAX_OUTPUT_CHARS] + "\n...[truncated]"


def _safe_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
    }


def _summarize_command(command: str) -> str:
    try:
        normalized = " ".join(
            (_normalize_command(command) if command else "").split()
        )
    except ValueError:
        normalized = " ".join((command or "").split())
    if not normalized:
        return "Running bash command"
    if len(normalized) <= 80:
        return f"Running {normalized}"
    return f"Running {normalized[:77]}..."


@tool("bash_tool", args_schema=BashToolInput)
def bash_tool(
    command: str,
    working_directory: str = ".",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    runtime: Annotated[ToolRuntime, InjectedToolArg] = None,
):
    """Execute a guarded shell-like command inside the workspace.

    Supported behavior:
    - workspace-scoped, current-conversation-scoped, or knowledge-scoped
      file listing, search, globbing, and inspection
    - guarded code-editing operations like `mkdir`, `touch`, `cp`, `mv`,
      and `sed -i` substitutions
    - shell-style pipes, `&&`, `>`, and `>>`

    Guardrails:
    - only allowlisted commands are permitted
    - execution stays inside the repository workspace, the current
      conversation directory, or the scoped knowledge roots under the
      centralized agent data layout
    - network, privilege, package-management, and process-control tools
      are blocked
    - destructive shell operators, command substitution, and multiline
      commands are rejected
    """
    writer = runtime.stream_writer if runtime else None
    step = _summarize_command(command)
    step_id = str(uuid.uuid4())
    if writer:
        writer(
            json.dumps(
                {
                    "event": "START",
                    "message": step,
                    "id": step_id,
                    "tool_name": "bash_tool",
                }
            )
        )

    try:
        allowed_roots = _allowed_roots(runtime)
        current_agent_id = _current_agent_id(runtime)
        current_agent_meta = _current_agent_meta(runtime)
        cwd = _resolve_working_directory(working_directory, allowed_roots)
        normalized_command = _normalize_command(command)
        pipelines = _validate_parsed_command(
            normalized_command,
            cwd,
            allowed_roots,
            current_agent_id=current_agent_id,
            current_agent_meta=current_agent_meta,
        )
        logger.info(
            "bash_tool executing command=%r cwd=%s pipelines=%s",
            command,
            cwd,
            len(pipelines),
        )

        completed = subprocess.run(
            ["/bin/bash", "-lc", normalized_command],
            cwd=str(cwd),
            env=_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        response = {
            "command": command,
            "normalized_command": normalized_command,
            "working_directory": str(cwd),
            "validated_pipelines": [
                {
                    "commands": pipeline.commands,
                    "redirect_op": pipeline.redirect_op,
                    "redirect_target": pipeline.redirect_target,
                }
                for pipeline in pipelines
            ],
            "exit_code": completed.returncode,
            "stdout": _truncate_output(completed.stdout),
            "stderr": _truncate_output(completed.stderr),
            "timed_out": False,
        }
        logger.info(
            "bash_tool completed exit_code=%s command=%r",
            completed.returncode,
            command,
        )
        return json.dumps(response, indent=2)
    except subprocess.TimeoutExpired as exc:
        try:
            cwd = _resolve_working_directory(
                working_directory,
                _allowed_roots(runtime),
            )
        except Exception:
            cwd = None
        response = {
            "command": command,
            "working_directory": str(cwd) if cwd else working_directory,
            "exit_code": None,
            "stdout": _truncate_output(exc.stdout or ""),
            "stderr": _truncate_output(exc.stderr or ""),
            "timed_out": True,
            "error": f"Command exceeded timeout of {timeout_seconds} seconds.",
        }
        logger.warning("bash_tool timed out command=%r", command)
        return json.dumps(response, indent=2)
    except Exception as exc:
        logger.warning("bash_tool rejected command=%r error=%s", command, exc)
        return f"bash_tool rejected the command: {exc}"
    finally:
        if writer:
            writer(
                json.dumps(
                    {
                        "event": "END",
                        "message": step,
                        "id": step_id,
                        "tool_name": "bash_tool",
                    }
                )
            )
