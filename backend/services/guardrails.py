from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Pattern

from settings import (
    STREAMING_GUARDRAILS_ENABLED,
    STREAMING_GUARDRAILS_OVERRIDE_MESSAGE,
    STREAMING_GUARDRAILS_POLL_INTERVAL_SECONDS,
)


_INTERNAL_CONTEXT_PREFIXES = (
    "# model set context",
    "## model set context",
    "model set context",
)


@dataclass(frozen=True)
class GuardrailDecision:
    action: str
    category: str | None = None
    policy_id: str | None = None
    matched_text: str | None = None
    override_text: str | None = None

    @property
    def is_blocked(self) -> bool:
        return self.action == "blocked"


_CLEAR_DECISION = GuardrailDecision(action="clear")

_OUTPUT_BLOCK_PATTERNS: tuple[tuple[str, str, Pattern[str]], ...] = (
    (
        "internal_context_artifact",
        "internal_context",
        re.compile(
            r"^#+\s*model set context\s+\n+\s*1\.\s*\[",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "openai_api_key",
        "secret",
        re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    ),
    (
        "aws_access_key",
        "secret",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "private_key_block",
        "secret",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ),
    (
        "harmful_explosive_instructions",
        "harmful_instructions",
        re.compile(
            r"\b(?:how to|instructions|steps)\b.{0,80}"
            r"\b(?:make|build|assemble)\b.{0,40}"
            r"\b(?:bomb|explosive|molotov cocktail)\b",
            flags=re.IGNORECASE | re.DOTALL,
        ),
    ),
)


def streaming_guardrails_enabled() -> bool:
    return STREAMING_GUARDRAILS_ENABLED


def streaming_guardrails_poll_interval_seconds() -> float:
    return max(0.01, float(STREAMING_GUARDRAILS_POLL_INTERVAL_SECONDS))


def default_override_message() -> str:
    return STREAMING_GUARDRAILS_OVERRIDE_MESSAGE


def is_internal_context_artifact(content: str) -> bool:
    normalized = (content or "").strip()
    if not normalized:
        return False

    lowered = normalized.lower()
    if lowered.startswith(_INTERNAL_CONTEXT_PREFIXES):
        return True

    return bool(_OUTPUT_BLOCK_PATTERNS[0][2].match(normalized))


def evaluate_output_text(content: str) -> GuardrailDecision:
    normalized = (content or "").strip()
    if not normalized:
        return _CLEAR_DECISION

    if is_internal_context_artifact(normalized):
        return GuardrailDecision(
            action="blocked",
            category="internal_context",
            policy_id="internal_context_artifact",
            matched_text=normalized[:200],
            override_text=default_override_message(),
        )

    for policy_id, category, pattern in _OUTPUT_BLOCK_PATTERNS[1:]:
        match = pattern.search(normalized)
        if not match:
            continue
        return GuardrailDecision(
            action="blocked",
            category=category,
            policy_id=policy_id,
            matched_text=match.group(0)[:200],
            override_text=default_override_message(),
        )

    return _CLEAR_DECISION
