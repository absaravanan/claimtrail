import os
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
if os.getenv("ANTROPHIC_KEY") and not os.getenv("ANTHROPIC_API_KEY"):
    os.environ["ANTHROPIC_API_KEY"] = os.environ["ANTROPHIC_KEY"]


MAX_TABLE_COLUMNS = 100
MAX_TOKENS = 40000
DEFAULT_RECURSION_LIMIT = int(os.getenv("AGENT_GRAPH_RECURSION_LIMIT", "1000"))
MEMORIES_LIMIT = 10
TOKEN_MAX_LIMIT = 1000000
DEFAULT_WORKSPACE_ID = "default"

DISPLAY_OUTPUT_VIA_UI_COMPONENT_TOOL_NAME = "display_output_via_ui_component"

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent


def _normalize_url_path(path: str) -> str:
    cleaned = path.strip()
    if not cleaned:
        return "/api/v1"
    normalized = f"/{cleaned.lstrip('/')}"
    return normalized.rstrip("/") or "/"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PROJECT_NAME: str = "Claimtrail"
    PROJECT_SLUG: str = "claimtrail"
    API_PREFIX: str | None = None
    APP_HOME: str = str(PROJECT_ROOT)
    APP_BACKEND_DIR: str | None = None
    DOCKER_IMAGE_NAME: str | None = None
    DEFAULT_AGENT_MODEL: str | None = None

    HOSTNAME: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:3000"
    API_BASE_URL: str | None = None

    DATABASE_URL: str
    REDIS_AUTH: str = "myredissecret"
    REDIS_URL: str | None = None

    BACKEND_TMP_DST_DIR: str | None = None
    AGENT_DATA_DIR: str = str(PROJECT_ROOT / "data")
    CONVERSATIONS_DIR: str | None = None
    AGENT_KNOWLEDGE_DIR: str | None = None

    OPENAI_MODEL_NAME: str = "gpt-5.4"

    LANGFUSE_PUBLIC_KEY: str | None = None
    LANGFUSE_SECRET_KEY: str | None = None
    LANGFUSE_HOST: str | None = None
    LANGFUSE_TRACING_ENABLED: bool = False
    LLM_CREDIT_TOKEN_LIMIT: int = 500000

    BUILD_MODE: str = "prod"
    PROD_BUILD: bool = False
    BACKEND_WORKERS: int = 1

    REPOSITORY_ROOT: str = ""
    EXTRA_BASH_ALLOWED_ROOTS: str = ""

    AUTH_ENABLED: bool = True
    ENVIRONMENT: str = ""
    DEFAULT_USER_ID: str = "dev-user-default"
    DEFAULT_USER_EMAIL: str = "dev@localhost.local"
    DEFAULT_USER_NAME: str = "Development User"
    ADMIN_EMAILS: str = ""

    # Signup abuse controls. Each new user gets a fresh LLM_CREDIT_TOKEN_LIMIT,
    # so email aliasing (you+1@gmail.com) and disposable inboxes are the primary
    # ways to farm free credit. Emails are canonicalized before identity lookup,
    # and disposable domains are refused at signup when this flag is on.
    BLOCK_DISPOSABLE_EMAILS: bool = True
    # Comma-separated extra domains to treat as disposable (merged with the
    # built-in list in services.auth_service).
    DISPOSABLE_EMAIL_DOMAINS: str = ""

    # Coarse ceiling (in estimated tokens) on the user-supplied text of a single
    # request. The credit meter records usage only *after* each LLM call, so an
    # abusive one-shot request with a giant prompt could otherwise overshoot the
    # per-user limit before anything blocks. 0 disables the guard.
    LLM_MAX_INPUT_TOKENS_PER_REQUEST: int = 250000

    JWT_SECRET_KEY: str = (
        "dev-secret-key-change-in-production-min-32-chars-required"
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str | None = None

    OTP_EXPIRY_MINUTES: int = 10
    OTP_MAX_VERIFY_ATTEMPTS: int = 3
    OTP_LENGTH: int = 6
    OTP_RATE_LIMIT_PER_EMAIL_PER_HOUR: int = 5

    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True
    EMAIL_FROM: str | None = None
    EMAIL_FROM_NAME: str | None = None

    MAX_ACTIVE_SESSIONS_PER_USER: int = 5

    CHAT_WIDGET_URL: str = "http://localhost:3100"

    CORS_ORIGINS: str = ""
    CORS_ORIGIN_REGEX: str = ""


    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_GLOBAL: str = "10000/minute"
    RATE_LIMIT_AGENT_INVOKE: str = "10/minute"
    RATE_LIMIT_CONVERSATION_SEND: str = "20/minute"
    RATE_LIMIT_DEFAULT: str = "6000/minute"
    STREAMING_GUARDRAILS_ENABLED: bool = False
    STREAMING_GUARDRAILS_POLL_INTERVAL_SECONDS: float = 0.15
    STREAMING_GUARDRAILS_OVERRIDE_MESSAGE: str = (
        "I can't continue showing this output."
    )

    @model_validator(mode="after")
    def apply_derived_defaults(self) -> "Settings":
        self.PROJECT_NAME = self.PROJECT_NAME.strip() or "Claimtrail"
        self.PROJECT_SLUG = (
            self.PROJECT_SLUG.strip().strip("/") or "claimtrail"
        )
        self.API_PREFIX = _normalize_url_path(
            self.API_PREFIX or f"/{self.PROJECT_SLUG}/api/v1"
        )
        self.APP_HOME = str(Path(self.APP_HOME).expanduser())
        if not self.APP_BACKEND_DIR:
            self.APP_BACKEND_DIR = str(Path(self.APP_HOME) / "backend")
        if not self.DOCKER_IMAGE_NAME:
            self.DOCKER_IMAGE_NAME = self.PROJECT_SLUG
        if not self.DEFAULT_AGENT_MODEL:
            self.DEFAULT_AGENT_MODEL = self.PROJECT_SLUG

        if not self.REDIS_URL:
            self.REDIS_URL = f"redis://:{self.REDIS_AUTH}@redis:6379/0"

        if not self.BACKEND_TMP_DST_DIR:
            self.BACKEND_TMP_DST_DIR = self.APP_HOME

        agent_data_root = Path(self.AGENT_DATA_DIR)
        if not self.CONVERSATIONS_DIR:
            self.CONVERSATIONS_DIR = str(agent_data_root / "conversations")
        if not self.AGENT_KNOWLEDGE_DIR:
            self.AGENT_KNOWLEDGE_DIR = str(agent_data_root / "knowledge")

        if not self.GOOGLE_REDIRECT_URI:
            self.GOOGLE_REDIRECT_URI = f"{self.base_url}/auth/google/callback"
        if not self.API_BASE_URL:
            self.API_BASE_URL = f"{self.base_url}/"

        if not self.EMAIL_FROM:
            self.EMAIL_FROM = self.SMTP_USER or f"noreply@{self.PROJECT_SLUG}.local"
        if not self.EMAIL_FROM_NAME:
            self.EMAIL_FROM_NAME = self.PROJECT_NAME

        if not self.AUTH_ENABLED and self.ENVIRONMENT.lower() == "production":
            raise ValueError(
                "AUTH_ENABLED=false is not allowed in production environments."
            )

        return self

    @property
    def base_url(self) -> str:
        return f"{self.HOSTNAME}{self.API_PREFIX}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def _runtime_root() -> Path:
    configured_root = settings.BACKEND_TMP_DST_DIR
    return Path(configured_root) if configured_root else PROJECT_ROOT


def runtime_directories() -> dict[str, Path]:
    root = _runtime_root()
    return {
        "backend": root / "tmp" / "backend",
        "embeddings_cache": root / "tmp" / "embeddings_cache",
        "files": root / "tmp" / "files",
        "misc": root / "tmp" / "misc",
        "files_artifacts": root / "tmp" / "artifacts" / "files",
    }


def ensure_runtime_directories() -> None:
    for path in runtime_directories().values():
        path.mkdir(parents=True, exist_ok=True)
    Path(settings.AGENT_DATA_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.CONVERSATIONS_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.AGENT_KNOWLEDGE_DIR).mkdir(parents=True, exist_ok=True)


def configure_runtime_environment() -> None:
    os.environ.setdefault("USER_AGENT", "myagent")
    ensure_runtime_directories()


def storage_layout_overrides() -> dict[str, bool]:
    agent_data_root = Path(settings.AGENT_DATA_DIR).resolve()
    expected_conversations = (agent_data_root / "conversations").resolve()
    expected_knowledge = (agent_data_root / "knowledge").resolve()
    actual_conversations = Path(settings.CONVERSATIONS_DIR).resolve()
    actual_knowledge = Path(settings.AGENT_KNOWLEDGE_DIR).resolve()
    return {
        "conversations_override": (
            actual_conversations != expected_conversations
        ),
        "knowledge_override": actual_knowledge != expected_knowledge,
    }


settings = get_settings()
directories = runtime_directories()

HOSTNAME = settings.HOSTNAME
BASE_URL = settings.base_url
FRONTEND_URL = settings.FRONTEND_URL
API_BASE_URL = settings.API_BASE_URL
DATABASE_URL = settings.DATABASE_URL
REDIS_URL = settings.REDIS_URL
PROJECT_NAME = settings.PROJECT_NAME
PROJECT_SLUG = settings.PROJECT_SLUG
API_PREFIX = settings.API_PREFIX
PREFIX = settings.API_PREFIX
APP_HOME = settings.APP_HOME
APP_BACKEND_DIR = settings.APP_BACKEND_DIR
DOCKER_IMAGE_NAME = settings.DOCKER_IMAGE_NAME
DEFAULT_AGENT_MODEL = settings.DEFAULT_AGENT_MODEL
BACKEND_TMP_DST_DIR = str(directories["backend"])
EMBEDDING_CACHE_DIR = str(directories["embeddings_cache"])
FILES_DIR = str(directories["files"])
MISC_DIR = str(directories["misc"])
FILES_ARTIFACTS_DIR = str(directories["files_artifacts"])
ARTIFACTS_DIR = str(Path(settings.BACKEND_TMP_DST_DIR) / "tmp" / "artifacts")
AGENT_DATA_DIR = settings.AGENT_DATA_DIR
CONVERSATIONS_DIR = settings.CONVERSATIONS_DIR
AGENT_KNOWLEDGE_DIR = settings.AGENT_KNOWLEDGE_DIR
OPENAI_MODEL_NAME = settings.OPENAI_MODEL_NAME
LANGFUSE_PUBLIC_KEY = settings.LANGFUSE_PUBLIC_KEY
LANGFUSE_SECRET_KEY = settings.LANGFUSE_SECRET_KEY
LANGFUSE_HOST = settings.LANGFUSE_HOST
LANGFUSE_TRACING_ENABLED = settings.LANGFUSE_TRACING_ENABLED
LLM_CREDIT_TOKEN_LIMIT = settings.LLM_CREDIT_TOKEN_LIMIT
BUILD_MODE = settings.BUILD_MODE.lower()
PROD_BUILD = settings.PROD_BUILD
BACKEND_WORKERS = settings.BACKEND_WORKERS
FILE_STORE_UPLOAD_URL = f"{BASE_URL}/file-stores/upload/"
REPOSITORY_ROOT = settings.REPOSITORY_ROOT
EXTRA_BASH_ALLOWED_ROOTS = tuple(
    root.strip()
    for root in settings.EXTRA_BASH_ALLOWED_ROOTS.split(",")
    if root.strip()
)
AUTH_ENABLED = settings.AUTH_ENABLED
DEFAULT_USER_ID = settings.DEFAULT_USER_ID
DEFAULT_USER_EMAIL = settings.DEFAULT_USER_EMAIL
DEFAULT_USER_NAME = settings.DEFAULT_USER_NAME
ADMIN_EMAILS = frozenset(
    email.strip().lower()
    for email in settings.ADMIN_EMAILS.split(",")
    if email.strip()
)
BLOCK_DISPOSABLE_EMAILS = settings.BLOCK_DISPOSABLE_EMAILS
DISPOSABLE_EMAIL_DOMAINS = frozenset(
    domain.strip().lower()
    for domain in settings.DISPOSABLE_EMAIL_DOMAINS.split(",")
    if domain.strip()
)
LLM_MAX_INPUT_TOKENS_PER_REQUEST = settings.LLM_MAX_INPUT_TOKENS_PER_REQUEST
JWT_SECRET_KEY = settings.JWT_SECRET_KEY
JWT_ALGORITHM = settings.JWT_ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES = settings.ACCESS_TOKEN_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS = settings.REFRESH_TOKEN_EXPIRE_DAYS
GOOGLE_CLIENT_ID = settings.GOOGLE_CLIENT_ID
GOOGLE_CLIENT_SECRET = settings.GOOGLE_CLIENT_SECRET
GOOGLE_REDIRECT_URI = settings.GOOGLE_REDIRECT_URI
OTP_EXPIRY_MINUTES = settings.OTP_EXPIRY_MINUTES
OTP_MAX_VERIFY_ATTEMPTS = settings.OTP_MAX_VERIFY_ATTEMPTS
OTP_LENGTH = settings.OTP_LENGTH
OTP_RATE_LIMIT_PER_EMAIL_PER_HOUR = settings.OTP_RATE_LIMIT_PER_EMAIL_PER_HOUR
SMTP_HOST = settings.SMTP_HOST
SMTP_PORT = settings.SMTP_PORT
SMTP_USER = settings.SMTP_USER
SMTP_PASSWORD = settings.SMTP_PASSWORD
SMTP_USE_TLS = settings.SMTP_USE_TLS
EMAIL_FROM = settings.EMAIL_FROM
EMAIL_FROM_NAME = settings.EMAIL_FROM_NAME
MAX_ACTIVE_SESSIONS_PER_USER = settings.MAX_ACTIVE_SESSIONS_PER_USER
CHAT_WIDGET_URL = settings.CHAT_WIDGET_URL
CORS_ORIGINS = [
    o.strip()
    for o in settings.CORS_ORIGINS.split(",")
    if o.strip()
]
CORS_ORIGIN_REGEX = settings.CORS_ORIGIN_REGEX
RATE_LIMIT_ENABLED = settings.RATE_LIMIT_ENABLED
RATE_LIMIT_GLOBAL = settings.RATE_LIMIT_GLOBAL
RATE_LIMIT_AGENT_INVOKE = settings.RATE_LIMIT_AGENT_INVOKE
RATE_LIMIT_CONVERSATION_SEND = settings.RATE_LIMIT_CONVERSATION_SEND
RATE_LIMIT_DEFAULT = settings.RATE_LIMIT_DEFAULT
STREAMING_GUARDRAILS_ENABLED = settings.STREAMING_GUARDRAILS_ENABLED
STREAMING_GUARDRAILS_POLL_INTERVAL_SECONDS = (
    settings.STREAMING_GUARDRAILS_POLL_INTERVAL_SECONDS
)
STREAMING_GUARDRAILS_OVERRIDE_MESSAGE = (
    settings.STREAMING_GUARDRAILS_OVERRIDE_MESSAGE
)
