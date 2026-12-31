import os
from dataclasses import dataclass, asdict

from langchain.chat_models import init_chat_model
from langchain_openai import OpenAIEmbeddings
from langchain_classic.storage import LocalFileStore
from langchain_classic.embeddings import CacheBackedEmbeddings

from settings import EMBEDDING_CACHE_DIR


# --------------- model catalog ---------------

@dataclass(frozen=True)
class Model:
    id: str
    provider: str
    label: str


CATALOG = [
    Model("claude-opus-5-5", "anthropic", "Claude Opus 5.5"),
    Model("claude-sonnet-4-6", "anthropic", "Claude Sonnet 4.6"),
    Model("gpt-5.4",                     "openai",       "GPT 5.4"),
    Model("gpt-4.1",                     "openai",       "GPT 4.1"),
    Model("gpt-4.1-mini",                "openai",       "GPT 4.1 Mini"),
    Model("gpt-4o",                      "openai",       "GPT-4o"),
    Model("gpt-4o-mini",                 "openai",       "GPT-4o Mini"),
    Model("o3-mini",                     "openai",       "o3 Mini"),
    Model("claude-sonnet-4-20250514",    "anthropic",    "Claude Sonnet 4"),
    Model("claude-3-5-sonnet-latest",    "anthropic",    "Claude 3.5 Sonnet"),
    Model("gemini-2.5-flash",            "google_genai", "Gemini 2.5 Flash"),
    Model("gemini-2.5-pro",              "google_genai", "Gemini 2.5 Pro"),
    Model("deepseek/deepseek-chat:free", "deepseek",     "DeepSeek Chat"),
    # OpenRouter (one key, many providers)
    Model("deepseek/deepseek-v4.1-flash-1017", "openrouter", "DeepSeek V4.1 Flash · OpenRouter"),
    Model("anthropic/claude-sonnet-4.5", "openrouter",   "Claude Sonnet 4.5 · OpenRouter"),
    Model("google/gemini-2.5-flash",     "openrouter",   "Gemini 2.5 Flash · OpenRouter"),
    Model("deepseek/deepseek-chat-v3.1", "openrouter",   "DeepSeek V3.1 · OpenRouter"),
]

# --------------- provider env keys (flat) ---------------

_KEY_FOR = {
    "openai":      "OPENAI_API_KEY",
    "anthropic":   "ANTHROPIC_API_KEY",
    "google_genai": "GOOGLE_API_KEY",
    "deepseek":    "DEEPSEEK_API_KEY",
    "openrouter":  "OPENROUTER_API_KEY",
}

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def use_openrouter() -> bool:
    """When OPENROUTER_API_KEY is set, every LLM call goes through OpenRouter (never OpenAI directly)."""
    return bool(os.getenv("OPENROUTER_API_KEY"))

_EXTRA_KWARGS = {
    "deepseek": {"base_url": "https://openrouter.ai/api/v1"},
}

# --------------- public API ---------------

DEFAULT_MODEL = os.getenv("DEFAULT_MODEL") or ("deepseek/deepseek-v4.1-flash-1017" if use_openrouter() else "gpt-5.4")


def _has_key(provider: str) -> bool:
    env = _KEY_FOR.get(provider)
    return bool(env and os.getenv(env))


def available_models() -> list[dict]:
    if use_openrouter():
        return [asdict(m) for m in CATALOG if m.provider == "openrouter"]
    return [asdict(m) for m in CATALOG if _has_key(m.provider)]


def openrouter_id(model_id: str) -> str:
    """Map a catalog id to its OpenRouter id, e.g. "gpt-4.1" -> "openai/gpt-4.1"."""
    if "/" in model_id:
        return model_id
    entry = next((m for m in CATALOG if m.id == model_id), None)
    prefix = {"openai": "openai", "anthropic": "anthropic", "google_genai": "google"}.get(entry.provider if entry else "openai", "openai")
    return f"{prefix}/{model_id}"


def chat_model(model_id: str = DEFAULT_MODEL, **overrides):
    if use_openrouter():
        return init_chat_model(
            openrouter_id(model_id), model_provider="openai", base_url=OPENROUTER_BASE_URL,
            api_key=os.getenv("OPENROUTER_API_KEY"), max_retries=3, **overrides,
        )
    entry = next((m for m in CATALOG if m.id == model_id), None)
    provider = entry.provider if entry else None
    extra = {**_EXTRA_KWARGS.get(provider or "", {}), **overrides}
    if provider == "anthropic":
        extra.setdefault("max_tokens", 12000)
    return init_chat_model(model_id, model_provider=provider, max_retries=3, **extra)


def web_search_model(model_id: str = DEFAULT_MODEL):
    """A chat model that can search the web: OpenRouter's ":online" variant, or OpenAI's web_search_preview tool."""
    if use_openrouter():
        return chat_model(f"{openrouter_id(model_id)}:online")
    return chat_model(model_id).bind_tools([{"type": "web_search_preview"}])


def openai_compatible_client(default_model: str):
    """(client, model) for code that uses the OpenAI SDK directly; routed through OpenRouter when configured."""
    from openai import OpenAI
    if use_openrouter():
        return OpenAI(base_url=OPENROUTER_BASE_URL, api_key=os.getenv("OPENROUTER_API_KEY")), openrouter_id(os.getenv("DOCUMENT_MODEL") or "google/gemini-2.5-flash")
    return OpenAI(), default_model


def embeddings(model: str = "text-embedding-3-large"):
    if use_openrouter():
        # Same embedding model (same vector size as stored data), served through OpenRouter.
        return OpenAIEmbeddings(
            model=openrouter_id(model), base_url=OPENROUTER_BASE_URL,
            api_key=os.getenv("OPENROUTER_API_KEY"), check_embedding_ctx_length=False,
        )
    return OpenAIEmbeddings(model=model)


def cached_embeddings(model: str = "text-embedding-3-large"):
    store = LocalFileStore(EMBEDDING_CACHE_DIR)
    return CacheBackedEmbeddings.from_bytes_store(
        embeddings(model), store, namespace=model, query_embedding_cache=True,
    )
