"""
Memory benchmark harness for Claimtrail.

Compares two modes:
- no_memory: clear canonical memories and ask the probe question
- standard_invoke_memory: invoke `memory_extraction_agent` through the standard `/agents/{agent_id}/invoke` path

Input JSON format:
[
  {
    "name": "language preference",
    "workspace_id": "1",
    "seed_messages": [
      "Remember that I prefer concise answers.",
      "Also, I live in Berlin."
    ],
    "manual_memories": [
      {"content": "User prefers concise answers", "context": "Communication preference"},
      {"content": "User lives in Berlin", "context": "Profile fact"}
    ],
    "probe_message": "Where does the user live and how should you answer?",
    "expected_output": "The user lives in Berlin and prefers concise answers."
  }
]
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import requests

from evaluation.benchmark import (
    BASE_URL,
    get_conversation_messages,
    llm_judge,
    send_conversation,
    wait_for_completion,
)


MEMORY_API_ROOT = f"{BASE_URL}/tools/memories"
AGENT_INVOKE_ROOT = f"{BASE_URL}/agents"
DEFAULT_TIMEOUT_SECONDS = 30


@dataclass
class MemoryBenchmarkCase:
    name: str
    seed_messages: list[str]
    probe_message: str
    expected_output: str
    manual_memories: list[dict[str, str]]
    workspace_id: str = "1"


@dataclass
class MemoryBenchmarkModeResult:
    case_name: str
    mode: str
    conversation_id: str | None
    agent_response: str | None
    memories_count: int
    score: float
    passed: bool
    reasoning: str
    error: str | None = None


def _request(method: str, url: str, **kwargs) -> requests.Response:
    response = requests.request(method, url, timeout=60, **kwargs)
    response.raise_for_status()
    return response


def clear_workspace_memories(workspace_id: str) -> None:
    _request("DELETE", f"{MEMORY_API_ROOT}/{workspace_id}")


def create_manual_memory(workspace_id: str, content: str, context: str) -> None:
    _request(
        "POST",
        f"{MEMORY_API_ROOT}/{workspace_id}",
        json={"content": content, "context": context},
    )


def list_workspace_memories(workspace_id: str) -> list[dict[str, Any]]:
    response = _request("GET", f"{MEMORY_API_ROOT}/{workspace_id}")
    return response.json().get("data", [])


def invoke_memory_extraction_agent(
    *,
    source_request_id: str,
    conversation_id: str,
    workspace_id: str,
) -> None:
    _request(
        "POST",
        f"{AGENT_INVOKE_ROOT}/memory_extraction_agent/invoke",
        json={
            "source_request_id": source_request_id,
            "conversation_id": conversation_id,
            "workspace_id": workspace_id,
            "trigger_type": "benchmark_standard_invoke",
            "trigger_ref": source_request_id,
        },
    )


def run_turn(
    message: str,
    workspace_id: str,
    *,
    max_wait_time: int = 180,
) -> tuple[str, str | None, str]:
    conversation_id, send_response = send_conversation(message, workspace_id=workspace_id)
    completed = wait_for_completion(conversation_id, max_wait_time=max_wait_time)
    if not completed:
        raise TimeoutError(f"Conversation {conversation_id} did not complete in time")
    messages = get_conversation_messages(conversation_id)
    assistant_messages = [msg for msg in messages if msg.get("role") == "assistant"]
    request_id = send_response.get("request_id")
    return (
        conversation_id,
        assistant_messages[-1].get("content") if assistant_messages else None,
        request_id,
    )


def run_seed_conversations(case: MemoryBenchmarkCase) -> list[tuple[str, str]]:
    completed_requests: list[tuple[str, str]] = []
    for message in case.seed_messages:
        conversation_id, _response, request_id = run_turn(message, case.workspace_id)
        completed_requests.append((conversation_id, request_id))
    return completed_requests


def wait_for_async_memories(workspace_id: str, *, min_count: int = 1, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> int:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        memories = list_workspace_memories(workspace_id)
        if len(memories) >= min_count:
            return len(memories)
        time.sleep(1)
    return len(list_workspace_memories(workspace_id))


def evaluate_probe(case: MemoryBenchmarkCase) -> tuple[str | None, str | None, float, bool, str]:
    conversation_id, response, _request_id = run_turn(case.probe_message, case.workspace_id)
    if response is None:
        return conversation_id, None, 0.0, False, "No assistant response"
    judged = llm_judge(case.probe_message, response, case.expected_output)
    return conversation_id, response, judged.score, judged.passed, judged.reasoning


def run_mode(case: MemoryBenchmarkCase, mode: str) -> MemoryBenchmarkModeResult:
    try:
        clear_workspace_memories(case.workspace_id)

        memories_count = 0
        if mode == "standard_invoke_memory":
            completed_requests = run_seed_conversations(case)
            for conversation_id, request_id in completed_requests:
                invoke_memory_extraction_agent(
                    source_request_id=request_id,
                    conversation_id=conversation_id,
                    workspace_id=case.workspace_id,
                )
            memories_count = wait_for_async_memories(
                case.workspace_id,
                min_count=max(1, len(case.manual_memories)),
            )

        conversation_id, response, score, passed, reasoning = evaluate_probe(case)
        if mode == "no_memory":
            memories_count = len(list_workspace_memories(case.workspace_id))
        return MemoryBenchmarkModeResult(
            case_name=case.name,
            mode=mode,
            conversation_id=conversation_id,
            agent_response=response,
            memories_count=memories_count,
            score=score,
            passed=passed,
            reasoning=reasoning,
        )
    except Exception as exc:
        return MemoryBenchmarkModeResult(
            case_name=case.name,
            mode=mode,
            conversation_id=None,
            agent_response=None,
            memories_count=0,
            score=0.0,
            passed=False,
            reasoning="",
            error=str(exc),
        )


def load_cases(path: str) -> list[MemoryBenchmarkCase]:
    raw_cases = json.loads(Path(path).read_text(encoding="utf-8"))
    return [MemoryBenchmarkCase(**raw) for raw in raw_cases]


def run_memory_benchmark(path: str) -> list[MemoryBenchmarkModeResult]:
    cases = load_cases(path)
    results: list[MemoryBenchmarkModeResult] = []
    for case in cases:
        for mode in ("no_memory", "standard_invoke_memory"):
            results.append(run_mode(case, mode))
    return results


def write_results(path: str, results: list[MemoryBenchmarkModeResult]) -> None:
    Path(path).write_text(
        json.dumps([asdict(result) for result in results], indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        raise SystemExit("Usage: python memory_benchmark.py <cases.json> [results.json]")
    cases_path = sys.argv[1]
    output_path = (
        sys.argv[2]
        if len(sys.argv) > 2
        else f"evals/memory_benchmark_results_{int(time.time())}.json"
    )
    benchmark_results = run_memory_benchmark(cases_path)
    write_results(output_path, benchmark_results)
    print(f"Wrote {len(benchmark_results)} benchmark results to {output_path}")
