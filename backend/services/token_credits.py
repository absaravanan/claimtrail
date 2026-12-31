from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cruds.db import LLMTokenUsageEvent, SessionLocal, UserTokenCredit
from settings import LLM_CREDIT_TOKEN_LIMIT, LLM_MAX_INPUT_TOKENS_PER_REQUEST

logger = logging.getLogger(__name__)


class RequestInputTooLargeError(RuntimeError):
    """Raised when a single request's user input exceeds the per-request cap."""

    def __init__(self, *, estimated_tokens: int, max_tokens: int) -> None:
        self.estimated_tokens = estimated_tokens
        self.max_tokens = max_tokens
        super().__init__(
            f"Request input is too large: ~{estimated_tokens} tokens "
            f"exceeds the per-request limit of {max_tokens}."
        )


def estimate_tokens(text: Any) -> int:
    """Cheap, provider-agnostic token estimate (~4 chars/token).

    Deliberately coarse and dependency-free; used only as an abuse ceiling, not
    for billing (real usage is metered from provider responses).
    """
    if text is None:
        return 0
    if not isinstance(text, str):
        text = str(text)
    return (len(text) + 3) // 4


def assert_input_within_request_cap(text: Any) -> None:
    """Reject a single request whose user text alone is abusively large.

    Guards against one-shot overshoot of the per-user credit limit, since usage
    is only recorded after each LLM call completes. No-op when the cap is 0.
    """
    max_tokens = int(LLM_MAX_INPUT_TOKENS_PER_REQUEST or 0)
    if max_tokens <= 0:
        return
    estimated = estimate_tokens(text)
    if estimated > max_tokens:
        raise RequestInputTooLargeError(
            estimated_tokens=estimated, max_tokens=max_tokens
        )


class TokenCreditExceededError(RuntimeError):
    """Raised when a user has exhausted their LLM token credit."""

    def __init__(
        self,
        user_id: str,
        *,
        token_limit: int,
        total_tokens_used: int,
    ) -> None:
        self.raise_error = True
        self.user_id = user_id
        self.token_limit = token_limit
        self.total_tokens_used = total_tokens_used
        remaining = max(0, token_limit - total_tokens_used)
        super().__init__(
            "LLM token credit exhausted for user "
            f"{user_id}. Used {total_tokens_used}/{token_limit} tokens "
            f"({remaining} remaining)."
        )


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    raw_usage: dict[str, Any] | None = None

    def normalized(self) -> "TokenUsage":
        input_tokens = max(0, int(self.input_tokens or 0))
        output_tokens = max(0, int(self.output_tokens or 0))
        total_tokens = max(0, int(self.total_tokens or 0))
        if total_tokens == 0:
            total_tokens = input_tokens + output_tokens
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            raw_usage=_json_safe(self.raw_usage or {}),
        )


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump())
    if hasattr(value, "dict"):
        return _json_safe(value.dict())
    return str(value)


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return dumped if isinstance(dumped, dict) else {}
    if hasattr(value, "dict"):
        dumped = value.dict()
        return dumped if isinstance(dumped, dict) else {}
    return {
        key: getattr(value, key)
        for key in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "input_tokens",
            "output_tokens",
            "cached_tokens",
            "reasoning_tokens",
        )
        if hasattr(value, key)
    }


def _int_from(mapping: dict[str, Any], *keys: str) -> int:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            continue
    return 0


def _usage_from_mapping(mapping: dict[str, Any]) -> TokenUsage | None:
    if not mapping:
        return None

    token_usage = mapping.get("token_usage")
    if token_usage is not None:
        nested = _usage_from_mapping(_as_dict(token_usage))
        if nested is not None:
            return TokenUsage(
                nested.input_tokens,
                nested.output_tokens,
                nested.total_tokens,
                raw_usage=mapping,
            ).normalized()

    usage = mapping.get("usage")
    if usage is not None:
        nested = _usage_from_mapping(_as_dict(usage))
        if nested is not None:
            return TokenUsage(
                nested.input_tokens,
                nested.output_tokens,
                nested.total_tokens,
                raw_usage=mapping,
            ).normalized()

    input_tokens = _int_from(mapping, "input_tokens", "prompt_tokens")
    output_tokens = _int_from(mapping, "output_tokens", "completion_tokens")
    total_tokens = _int_from(mapping, "total_tokens")
    if input_tokens or output_tokens or total_tokens:
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            raw_usage=mapping,
        ).normalized()
    return None


def extract_token_usage(value: Any) -> TokenUsage | None:
    """Extract token usage from LangChain result objects or OpenAI responses."""
    direct = _usage_from_mapping(_as_dict(value))
    if direct is not None:
        return direct

    llm_output = getattr(value, "llm_output", None)
    from_llm_output = _usage_from_mapping(_as_dict(llm_output))
    if from_llm_output is not None:
        return from_llm_output

    usage = getattr(value, "usage", None)
    from_usage = _usage_from_mapping(_as_dict(usage))
    if from_usage is not None:
        return from_usage

    generations = getattr(value, "generations", None) or []
    for generation_group in generations:
        group = generation_group if isinstance(generation_group, list) else [generation_group]
        for generation in group:
            message = getattr(generation, "message", None)
            if message is None:
                continue
            usage_metadata = getattr(message, "usage_metadata", None)
            from_usage_metadata = _usage_from_mapping(_as_dict(usage_metadata))
            if from_usage_metadata is not None:
                return from_usage_metadata
            response_metadata = getattr(message, "response_metadata", None)
            from_response_metadata = _usage_from_mapping(_as_dict(response_metadata))
            if from_response_metadata is not None:
                return from_response_metadata
    return None


def get_or_create_user_credit(
    user_id: str,
    *,
    db: Session | None = None,
) -> UserTokenCredit:
    owns_session = db is None
    session = db or SessionLocal()
    try:
        credit = (
            session.query(UserTokenCredit)
            .filter(UserTokenCredit.user_id == user_id)
            .first()
        )
        if credit is not None:
            return credit

        credit = UserTokenCredit(
            user_id=user_id,
            token_limit=LLM_CREDIT_TOKEN_LIMIT,
            input_tokens_used=0,
            output_tokens_used=0,
            total_tokens_used=0,
        )
        session.add(credit)
        try:
            session.commit()
            if hasattr(session, "refresh"):
                session.refresh(credit)
        except IntegrityError:
            session.rollback()
            credit = (
                session.query(UserTokenCredit)
                .filter(UserTokenCredit.user_id == user_id)
                .first()
            )
            if credit is None:
                raise
        return credit
    finally:
        if owns_session:
            session.close()


def _locked_credit(session: Session, user_id: str) -> UserTokenCredit:
    credit = (
        session.query(UserTokenCredit)
        .filter(UserTokenCredit.user_id == user_id)
        .with_for_update()
        .first()
    )
    if credit is None:
        credit = UserTokenCredit(
            user_id=user_id,
            token_limit=LLM_CREDIT_TOKEN_LIMIT,
            input_tokens_used=0,
            output_tokens_used=0,
            total_tokens_used=0,
        )
        session.add(credit)
        session.flush()
    return credit


def _raise_if_exhausted(credit: UserTokenCredit) -> None:
    if int(credit.total_tokens_used or 0) >= int(credit.token_limit or 0):
        raise TokenCreditExceededError(
            credit.user_id,
            token_limit=int(credit.token_limit or 0),
            total_tokens_used=int(credit.total_tokens_used or 0),
        )


def assert_user_has_credit(user_id: str | None) -> None:
    if not user_id:
        return
    from services.jobs.system_user import is_system_user

    if is_system_user(user_id):
        # Background runs are budgeted per schedule/connector, not per user
        # credit; usage is still recorded under the system id.
        return
    db = SessionLocal()
    try:
        credit = _locked_credit(db, user_id)
        _raise_if_exhausted(credit)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def record_llm_usage(
    *,
    user_id: str | None,
    usage: TokenUsage | None,
    workspace_id: str | None = None,
    conversation_id: str | None = None,
    request_id: str | None = None,
    agent_id: str | None = None,
    model: str | None = None,
    provider: str | None = None,
    meta: dict[str, Any] | None = None,
) -> TokenUsage | None:
    if not user_id or usage is None:
        return None
    normalized = usage.normalized()
    if normalized.total_tokens <= 0:
        return None

    db = SessionLocal()
    try:
        credit = _locked_credit(db, user_id)
        event = LLMTokenUsageEvent(
            event_id=str(uuid.uuid4()),
            user_id=user_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            request_id=request_id,
            agent_id=agent_id,
            model=model,
            provider=provider,
            input_tokens=normalized.input_tokens,
            output_tokens=normalized.output_tokens,
            total_tokens=normalized.total_tokens,
            raw_usage=_json_safe(normalized.raw_usage or {}),
            meta=_json_safe(meta or {}),
        )
        db.add(event)
        credit.input_tokens_used = int(credit.input_tokens_used or 0) + normalized.input_tokens
        credit.output_tokens_used = int(credit.output_tokens_used or 0) + normalized.output_tokens
        credit.total_tokens_used = int(credit.total_tokens_used or 0) + normalized.total_tokens
        credit.updated_at = datetime.now()
        db.commit()
        if int(credit.total_tokens_used or 0) > int(credit.token_limit or 0):
            raise TokenCreditExceededError(
                user_id,
                token_limit=int(credit.token_limit or 0),
                total_tokens_used=int(credit.total_tokens_used or 0),
            )
        return normalized
    except TokenCreditExceededError:
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to record LLM token usage for user %s", user_id)
        raise
    finally:
        db.close()


def get_user_credit_summary(user_id: str) -> dict[str, int | str]:
    db = SessionLocal()
    try:
        credit = get_or_create_user_credit(user_id, db=db)
        token_limit = int(credit.token_limit or 0)
        total_tokens_used = int(credit.total_tokens_used or 0)
        return {
            "user_id": user_id,
            "token_limit": token_limit,
            "input_tokens_used": int(credit.input_tokens_used or 0),
            "output_tokens_used": int(credit.output_tokens_used or 0),
            "total_tokens_used": total_tokens_used,
            "remaining_tokens": max(0, token_limit - total_tokens_used),
        }
    finally:
        db.close()


def summarize_request_usage(request_id: str | None) -> dict[str, int]:
    if not request_id:
        return {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }
    db = SessionLocal()
    try:
        events = (
            db.query(LLMTokenUsageEvent)
            .filter(LLMTokenUsageEvent.request_id == request_id)
            .all()
        )
        return {
            "input_tokens": sum(int(event.input_tokens or 0) for event in events),
            "output_tokens": sum(int(event.output_tokens or 0) for event in events),
            "total_tokens": sum(int(event.total_tokens or 0) for event in events),
            "event_count": len(events),
        }
    finally:
        db.close()


class TokenCreditCallbackHandler(BaseCallbackHandler):
    def __init__(
        self,
        *,
        user_id: str | None,
        workspace_id: str | None = None,
        conversation_id: str | None = None,
        request_id: str | None = None,
        agent_id: str | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> None:
        self.user_id = user_id
        self.workspace_id = workspace_id
        self.conversation_id = conversation_id
        self.request_id = request_id
        self.agent_id = agent_id
        self.model = model
        self.provider = provider

    def on_llm_start(self, serialized, prompts, **kwargs) -> None:
        assert_user_has_credit(self.user_id)

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:
        assert_user_has_credit(self.user_id)

    def on_llm_end(self, response, **kwargs) -> None:
        usage = extract_token_usage(response)
        if usage is None:
            return
        metadata = kwargs.get("metadata") or {}
        record_llm_usage(
            user_id=self.user_id or metadata.get("user_id"),
            usage=usage,
            workspace_id=self.workspace_id or metadata.get("workspace_id"),
            conversation_id=self.conversation_id or metadata.get("conversation_id"),
            request_id=self.request_id or metadata.get("request_id"),
            agent_id=self.agent_id or metadata.get("agent_id"),
            model=self.model or metadata.get("model"),
            provider=self.provider or metadata.get("provider"),
            meta={"source": "langchain_callback"},
        )


def token_credit_callback(
    *,
    user_id: str | None,
    workspace_id: str | None = None,
    conversation_id: str | None = None,
    request_id: str | None = None,
    agent_id: str | None = None,
    model: str | None = None,
    provider: str | None = None,
) -> TokenCreditCallbackHandler:
    return TokenCreditCallbackHandler(
        user_id=user_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        request_id=request_id,
        agent_id=agent_id,
        model=model,
        provider=provider,
    )


__all__ = [
    "RequestInputTooLargeError",
    "TokenCreditCallbackHandler",
    "TokenCreditExceededError",
    "TokenUsage",
    "assert_input_within_request_cap",
    "assert_user_has_credit",
    "estimate_tokens",
    "extract_token_usage",
    "get_or_create_user_credit",
    "get_user_credit_summary",
    "record_llm_usage",
    "summarize_request_usage",
    "token_credit_callback",
]
