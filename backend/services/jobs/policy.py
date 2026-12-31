"""Retry / timeout policy for background jobs (pure, no DB)."""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass, field
from typing import Any



class PermanentJobError(Exception):
    """Raise to fail a job immediately (no retry), straight to the dead-letter queue."""


class JobTimeout(Exception):
    """A job exceeded its ``timeout_s``. Retryable like any other failure."""


@dataclass(frozen=True)
class JobPolicy:
    max_retries: int = 3
    backoff_base_s: float = 10.0
    backoff_max_s: float = 3600.0
    jitter: float = 0.2
    timeout_s: float | None = 900.0
    dead_letter: bool = True
    # Exception class names that are never retried (besides PermanentJobError).
    no_retry_on: tuple[str, ...] = field(default_factory=tuple)

    def to_kwargs(self) -> dict[str, Any]:
        data = asdict(self)
        data["no_retry_on"] = list(self.no_retry_on)
        return data

    @classmethod
    def from_kwargs(cls, data: dict[str, Any] | None, default: "JobPolicy | None" = None) -> "JobPolicy":
        base = asdict(default or cls())
        for key, value in (data or {}).items():
            if key in base and value is not None:
                base[key] = value
        base["no_retry_on"] = tuple(base.get("no_retry_on") or ())
        return cls(**base)


def backoff_seconds(policy: JobPolicy, attempt: int, *, rng: random.Random | None = None) -> float:
    """Exponential backoff for retry number ``attempt`` (0-based), capped, with jitter."""
    raw = min(policy.backoff_max_s, policy.backoff_base_s * (2**attempt))
    if policy.jitter:
        r = (rng or random).uniform(-policy.jitter, policy.jitter)
        raw = raw * (1 + r)
    return max(0.0, min(policy.backoff_max_s, raw))


def should_retry(policy: JobPolicy, exc: BaseException, attempts_done: int) -> bool:
    """``attempts_done`` counts previous failed attempts (procrastinate ``job.attempts``)."""
    if isinstance(exc, PermanentJobError):
        return False
    if type(exc).__name__ in policy.no_retry_on:
        return False
    return attempts_done < policy.max_retries


POLICY_KWARG = "_policy"


