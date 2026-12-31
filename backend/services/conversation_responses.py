import asyncio
import logging
from typing import Any, Dict, Optional

import requests

from endpoints.schemas import (
    SendMessageFinalResponse,
    StructuredOutputResponseFormat,
)
from utils.response_text import extract_final_reply_text
from services.token_credits import token_credit_callback
from utils.models import DEFAULT_MODEL, chat_model

logger = logging.getLogger(__name__)


def load_structured_output_response_format(
    value: Any,
) -> Optional[StructuredOutputResponseFormat]:
    if value is None:
        return None
    if isinstance(value, StructuredOutputResponseFormat):
        return value
    if isinstance(value, dict):
        return StructuredOutputResponseFormat.model_validate(value)
    raise ValueError("Unsupported structured output response format payload")


def _coerce_structured_output_payload(value: Any) -> Dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return value
    raise ValueError("Structured output did not match the requested schema")


def _build_langchain_structured_schema(response_format) -> Dict[str, Any]:
    json_schema = response_format.json_schema
    schema = dict(json_schema.schema_ or {})
    schema.setdefault("title", json_schema.name)
    schema.setdefault(
        "description",
        f"Structured output for {json_schema.name}",
    )
    return schema


async def extract_structured_output_from_content(
    *,
    content: str,
    response_format,
    llm_model: Optional[str] = None,
    user_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    request_id: Optional[str] = None,
    agent_id: Optional[str] = None,
) -> Dict[str, Any]:
    json_schema = response_format.json_schema
    schema = _build_langchain_structured_schema(response_format)
    strict = json_schema.strict if json_schema.strict is not None else True
    extractor = chat_model(llm_model or DEFAULT_MODEL).with_structured_output(
        schema,
        method="json_schema",
        strict=strict,
        include_raw=True,
    )
    prompt = (
        "Extract structured data from the assistant response below. "
        "Follow the provided JSON schema exactly. "
        "Do not invent facts that are not present in the content.\n\n"
        "Assistant response:\n"
        f"{content}"
    )

    try:
        result = await asyncio.to_thread(
            extractor.invoke,
            prompt,
            config={
                "callbacks": [
                    token_credit_callback(
                        user_id=user_id,
                        workspace_id=workspace_id,
                        conversation_id=conversation_id,
                        request_id=request_id,
                        agent_id=agent_id or "structured_response_extractor",
                        model=llm_model or DEFAULT_MODEL,
                    )
                ],
                "metadata": {
                    "user_id": user_id,
                    "workspace_id": workspace_id,
                    "conversation_id": conversation_id,
                    "request_id": request_id,
                    "agent_id": agent_id or "structured_response_extractor",
                    "llm_model": llm_model,
                },
            },
        )
    except Exception as exc:
        logger.error("Structured output extraction failed: %s", exc)
        raise ValueError("Structured output extraction failed") from exc

    parsing_error = result.get("parsing_error") if isinstance(result, dict) else None
    if parsing_error is not None:
        raise ValueError(f"Structured output parsing failed: {parsing_error}")

    raw_response = result.get("raw") if isinstance(result, dict) else None
    raw_kwargs = getattr(raw_response, "additional_kwargs", {}) or {}
    refusal = raw_kwargs.get("refusal")
    if refusal:
        raise ValueError(f"Structured output refused: {refusal}")

    parsed = result.get("parsed") if isinstance(result, dict) else result
    if parsed is None:
        raise ValueError("Structured output could not be generated")

    return _coerce_structured_output_payload(parsed)


async def build_completed_final_response_from_messages(
    *,
    conversation_id: str,
    request_id: str,
    messages: list[dict[str, Any]],
    response_format: StructuredOutputResponseFormat | dict[str, Any] | None = None,
    llm_model: Optional[str] = None,
    user_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
) -> SendMessageFinalResponse:
    request_messages = [
        message for message in messages if message.get("request_id") == request_id
    ]
    content = extract_final_reply_text(request_messages)
    if content is None:
        return SendMessageFinalResponse(
            conversation_id=conversation_id,
            request_id=request_id,
            status="failed",
            detail="Request completed but no final assistant message was found",
        )

    response = SendMessageFinalResponse(
        conversation_id=conversation_id,
        request_id=request_id,
        status="completed",
        content=content,
    )
    parsed_response_format = load_structured_output_response_format(response_format)
    if parsed_response_format is None:
        return response

    response.structured_output = await extract_structured_output_from_content(
        content=content,
        response_format=parsed_response_format,
        llm_model=llm_model,
        user_id=user_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        request_id=request_id,
    )
    return response


async def post_conversation_response_callback(
    *,
    callback_url: str,
    response: SendMessageFinalResponse,
) -> None:
    payload = response.model_dump(mode="json", by_alias=True)

    def _send() -> None:
        callback_response = requests.post(
            callback_url,
            json=payload,
            timeout=30,
        )
        callback_response.raise_for_status()

    try:
        await asyncio.to_thread(_send)
    except Exception as exc:
        logger.error(
            "Conversation response callback failed url=%s error=%s",
            callback_url,
            exc,
        )
