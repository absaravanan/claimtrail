from __future__ import annotations
import datetime as dt
from pydantic import BaseModel, Field
from typing import Optional, List, Union, TypeVar, Generic, Any, Literal
from enum import Enum
import uuid
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, EmailStr, Field, validator
from datetime import datetime
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, Annotated, ClassVar, List, Optional, Dict, NotRequired
from enum import Enum
import os
import re
from operator import add
from typing import Optional, ClassVar, Dict, Any, List, TypeVar, Generic, Literal

from langgraph.graph import MessagesState
from langgraph.graph.message import add_messages
from pydantic import Field, BaseModel, ConfigDict, computed_field
from typing import Annotated, Sequence, TypedDict

from langchain_core.messages import HumanMessage, BaseMessage
from langgraph.graph.message import add_messages
from langgraph.graph.ui import AnyUIMessage, ui_message_reducer, push_ui_message

from pydantic import BaseModel, Field
from typing import List, Optional, Literal, Union, Dict, Any
from enum import Enum
import time

from langgraph.managed.is_last_step import RemainingSteps
from settings import API_BASE_URL, DEFAULT_AGENT_MODEL
from urllib.parse import urljoin, quote
from langgraph.checkpoint.base import CheckpointMetadata


class AgentRequestBase(BaseModel):
    agent_id: Optional[str] = None
    user_id: Optional[str] = None
    user_email: Optional[str] = None
    workspace_id: Optional[str] = None
    customer_id: Optional[str] = None
    schema_name: Optional[str] = None
    kind: Optional[str] = None
    resume_message: Optional[str] = None
    resume: Optional[bool] = False
    resume_values: Optional[Union[dict, list]] = None
    autonomy: Optional[int] = 3
    enc_token: Optional[str] = None
    llm_model: Optional[str] = None


class SkillScope(str, Enum):
    GLOBAL = "global"
    USER = "user"


class SkillAssignmentKind(str, Enum):
    DEFAULT_LOAD = "default_load"
    ALLOW = "allow"


class QuickPromptScope(str, Enum):
    GLOBAL = "global"
    USER = "user"


class QuickPromptResponse(BaseModel):
    quick_prompt_id: str
    title: str
    text: str
    icon: Optional[str] = None
    scope_type: QuickPromptScope
    user_id: Optional[str] = None
    sort_order: int = 0
    is_active: bool = True
    show_in_empty_chat: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class QuickPromptCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=8000)
    icon: Optional[str] = None
    sort_order: int = Field(default=0, ge=0, le=9999)
    show_in_empty_chat: bool = True
    meta: Dict[str, Any] = Field(default_factory=dict)


class QuickPromptUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    text: Optional[str] = Field(default=None, min_length=1, max_length=8000)
    icon: Optional[str] = None
    sort_order: Optional[int] = Field(default=None, ge=0, le=9999)
    is_active: Optional[bool] = None
    show_in_empty_chat: Optional[bool] = None
    meta: Optional[Dict[str, Any]] = None


class SkillDefinition(BaseModel):
    skill_id: str
    name: str
    slug: str
    summary: str
    scope_type: SkillScope
    user_id: Optional[str] = None
    allowed_agent_ids: List[str] = Field(default_factory=list)
    default_agent_ids: List[str] = Field(default_factory=list)
    updated_at: Optional[datetime] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class SkillResponse(SkillDefinition):
    content: str
    is_active: bool = True
    is_public: bool = False
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None


class SkillCreateRequest(BaseModel):
    name: str
    slug: Optional[str] = None
    summary: str = ""
    content: str
    scope_type: SkillScope = SkillScope.USER
    user_id: Optional[str] = None
    is_public: bool = False
    meta: Dict[str, Any] = Field(default_factory=dict)


class SkillUpdateRequest(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    summary: Optional[str] = None
    content: Optional[str] = None
    scope_type: Optional[SkillScope] = None
    user_id: Optional[str] = None
    is_public: Optional[bool] = None
    is_active: Optional[bool] = None
    meta: Optional[Dict[str, Any]] = None


class SkillAssignmentRequest(BaseModel):
    meta: Dict[str, Any] = Field(default_factory=dict)


class EvalRunStatusValue(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class EvalPromptRunStatusValue(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class EvalPromptDefinition(BaseModel):
    prompt_id: str
    position: int
    name: Optional[str] = None
    prompt_text: str
    expected_output: Optional[Dict[str, Any]] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class EvalPromptInput(BaseModel):
    name: Optional[str] = None
    prompt_text: str
    expected_output: Optional[Dict[str, Any]] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class EvalDefinition(BaseModel):
    eval_id: str
    name: str
    description: str
    agent_id: str
    created_by: Optional[str] = None
    is_active: bool = True
    prompt_count: int = 0
    updated_at: Optional[datetime] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class EvalResponse(EvalDefinition):
    prompts: List[EvalPromptDefinition] = Field(default_factory=list)
    created_at: Optional[datetime] = None


class EvalCreateRequest(BaseModel):
    name: str
    description: str = ""
    agent_id: str
    prompts: List[EvalPromptInput] = Field(default_factory=list)
    meta: Dict[str, Any] = Field(default_factory=dict)


class EvalUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    agent_id: Optional[str] = None
    prompts: Optional[List[EvalPromptInput]] = None
    is_active: Optional[bool] = None
    meta: Optional[Dict[str, Any]] = None


class EvalRunRequest(BaseModel):
    worker_count: int = Field(default=1, ge=1, le=20)


class EvalRunDefinition(BaseModel):
    run_id: str
    eval_id: str
    started_by: Optional[str] = None
    agent_id: str
    status: EvalRunStatusValue
    worker_count: int
    total_prompts: int
    pending_prompt_count: int
    completed_prompt_count: int
    failed_prompt_count: int
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class EvalPromptRunDefinition(BaseModel):
    prompt_run_id: str
    run_id: str
    prompt_id: str
    conversation_id: Optional[str] = None
    request_id: Optional[str] = None
    position: int
    prompt_name: Optional[str] = None
    prompt_text: str
    expected_output: Optional[Dict[str, Any]] = None
    status: EvalPromptRunStatusValue
    final_output: Optional[str] = None
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class AgentRuntimeKindValue(str, Enum):
    SUPERVISOR = "supervisor"
    DIRECT = "direct"
    BROWSER = "browser"
    MEMORY_EXTRACTION = "memory_extraction"
    STRUCTURED_FOLLOWUP = "structured_followup"
    STRUCTURED_TITLE = "structured_title"


class AgentToolType(str, Enum):
    LOCAL = "local"
    MCP = "mcp"


class AgentToolDefinition(BaseModel):
    tool_id: str
    name: str
    description: str = ""
    tool_type: AgentToolType
    source_key: Optional[str] = None
    is_active: bool = True
    meta: Dict[str, Any] = Field(default_factory=dict)
    input_schema: Optional[Any] = None
    output_schema: Optional[Any] = None
    output_type: Optional[str] = None
    schema_source: Optional[str] = None


class AgentDefinition(BaseModel):
    agent_id: str
    name: str
    slug: str
    description: str = ""
    runtime_kind: AgentRuntimeKindValue
    request_model_key: str
    message_name: str
    structured_response_key: Optional[str] = None
    structured_response_source_key: Optional[str] = None
    structured_response_default: Optional[Any] = None
    allow_background_run: bool = False
    show_in_supervisor: bool = True
    is_active: bool = True
    is_public: bool = False
    tool_ids: List[str] = Field(default_factory=list)
    updated_at: Optional[datetime] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class AgentResponse(AgentDefinition):
    prompt: str
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None


class AgentCreateRequest(BaseModel):
    name: str
    slug: Optional[str] = None
    description: str = ""
    prompt: str
    runtime_kind: AgentRuntimeKindValue = AgentRuntimeKindValue.DIRECT
    request_model_key: str = "conversation"
    message_name: Optional[str] = None
    structured_response_key: Optional[str] = None
    structured_response_source_key: Optional[str] = None
    structured_response_default: Optional[Any] = None
    allow_background_run: bool = False
    show_in_supervisor: bool = True
    is_public: bool = False
    tool_ids: List[str] = Field(default_factory=list)
    meta: Dict[str, Any] = Field(default_factory=dict)


class AgentUpdateRequest(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    prompt: Optional[str] = None
    runtime_kind: Optional[AgentRuntimeKindValue] = None
    request_model_key: Optional[str] = None
    message_name: Optional[str] = None
    structured_response_key: Optional[str] = None
    structured_response_source_key: Optional[str] = None
    structured_response_default: Optional[Any] = None
    allow_background_run: Optional[bool] = None
    show_in_supervisor: Optional[bool] = None
    is_public: Optional[bool] = None
    is_active: Optional[bool] = None
    tool_ids: Optional[List[str]] = None
    meta: Optional[Dict[str, Any]] = None


class SendMessageRequest(AgentRequestBase):
    conversation_id: str
    message: str
    client_message_id: Optional[str] = None
    is_hidden: bool = False


class SendMessageFinalRequest(AgentRequestBase):
    conversation_id: Optional[str] = None
    message: str
    client_message_id: Optional[str] = None
    is_hidden: bool = False
    response_format: Optional["StructuredOutputResponseFormat"] = None
    callback_url: Optional[str] = None


class StructuredOutputJsonSchema(BaseModel):
    name: str
    schema_: Dict[str, Any] = Field(alias="schema")
    strict: Optional[bool] = True

    model_config = ConfigDict(populate_by_name=True)


class StructuredOutputResponseFormat(BaseModel):
    type: Literal["json_schema"]
    json_schema: StructuredOutputJsonSchema


class SendMessageResponse(BaseModel):
    request_id: str
    status: str
    message: str


class SendMessageFinalResponse(BaseModel):
    conversation_id: str
    request_id: str
    status: Literal["completed", "failed", "timeout", "processing"]
    content: Optional[str] = None
    detail: Optional[str] = None
    structured_output: Optional[Dict[str, Any]] = None


class APIResponse(BaseModel):
    status: Optional[str] = None
    message: Optional[str] = None


@dataclass
class ContextSchema:
    user_id: str
    workspace_id: Optional[str]
    user_email: Optional[str] = None
    request_id: Optional[str] = None
    conversation_id: Optional[str] = None
    autonomy: Optional[int] = 3
    enc_token: Optional[str] = None
    auth_header: Optional[str] = None
    access_token: Optional[str] = None
    current_agent_id: Optional[str] = None
    current_agent_meta: dict[str, Any] = field(default_factory=dict)
    skill_definitions: list[SkillDefinition] = field(default_factory=list)
    default_skill_ids: list[str] = field(default_factory=list)
    skill_contents: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if self.autonomy is not None and not (1 <= self.autonomy <= 5):
            raise ValueError(f"autonomy must be between 1 and 5, got {self.autonomy}")


T = TypeVar('T')


class SuccessResponse(BaseModel, Generic[T]):
    """Generic success response wrapper for API responses.
    
    Args:
        T: The type of data being wrapped in the response
    """
    data: T
    status: str = "SUCCESS"
    message: str = "Operation completed successfully"

    @classmethod
    def create(cls, data: T, message: Optional[str] = None) -> "SuccessResponse[T]":
        """Create a success response with the given data and optional custom message."""
        return cls(
            data=data,
            message=message if message is not None else cls.model_fields["message"].default
        )


class StatusResponse(BaseModel):
    status: str
    version: str
    timestamp: str
    message: Optional[str] = None


class CheckpointMetadataOptional(CheckpointMetadata):
    writes: dict[str, Any] | None
    

class CheckpointConfigurable(BaseModel):
    thread_id: str
    checkpoint_ns: str
    checkpoint_id: str


class CheckpointResponse(BaseModel):
    configurable: CheckpointConfigurable
    parent_configurable: CheckpointConfigurable | None
    metadata: CheckpointMetadataOptional


class ErrorDetail(BaseModel):
    message: str
    domain: str
    reason: str
    location: str


class Error(BaseModel):
    code: int
    message: str
    status: str
    details: Optional[List[ErrorDetail]] = None


class PaginationMeta(BaseModel):
    """Metadata for paginated responses"""
    total_count: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_previous: bool


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated response wrapper for API responses"""
    data: List[T]
    meta: PaginationMeta
    status: str = "SUCCESS"
    message: str = "Operation completed successfully"

    @classmethod
    def create(
        cls,
        data: List[T],
        total_count: int,
        page: int,
        page_size: int,
        message: Optional[str] = None
    ) -> "PaginatedResponse[T]":
        """Create a paginated response with the given data and pagination details"""
        total_pages = (total_count + page_size - 1) // page_size
        meta = PaginationMeta(
            total_count=total_count,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_previous=page > 1
        )
        return cls(
            data=data,
            meta=meta,
            message=message if message is not None else cls.__fields__["message"].default
        )

    class Config:
        json_encoders = {
            dt.datetime: lambda v: v.isoformat()
        }


class ErrorResponse(BaseModel):
    error: Error

    @classmethod
    def create(
        cls, *, code: int, message: str, status: str = "FAILED", 
        details: Optional[List[ErrorDetail]] = None
    ) -> "ErrorResponse":
        return cls(
            error=Error(
                code=code,
                message=message,
                status=status,
                details=details
            )
        )



class MemoryCreate(BaseModel):
    content: str
    context: Optional[str] = ""


class MemoryResponse(BaseModel):
    id: str
    memory_id: str
    content: str
    context: str
    created_at: dt.datetime
    updated_at: dt.datetime
    score: Optional[float] = None
    scope_type: Optional[str] = None
    memory_type: Optional[str] = None
    title: Optional[str] = None
    summary: Optional[str] = None
    status: Optional[str] = None
    confidence: Optional[float] = None

    @classmethod
    def from_record(cls, record):
        mid = str(record.memory_id)
        return cls(
            id=mid,
            memory_id=mid,
            content=str(record.content or ""),
            context=str(record.context or ""),
            created_at=record.created_at,
            updated_at=record.updated_at,
            score=None,
            scope_type=getattr(record.scope_type, "value", str(record.scope_type)),
            memory_type=getattr(record.memory_type, "value", str(record.memory_type)),
            title=record.title,
            summary=getattr(record, "summary", None) or "",
            status=getattr(record.status, "value", str(record.status)) if record.status else None,
            confidence=getattr(record, "confidence", None),
        )

    class Config:
        populate_by_name = True
        json_encoders = {
            uuid.UUID: str
        }


class ConversationUpdateRequest(BaseModel):
    """Request model for updating conversation metadata"""
    is_hidden: Optional[bool] = None
    title: Optional[str] = None
    meta: Optional[dict] = None

    class Config:
        json_schema_extra = {
            "example": {
                "is_hidden": False,
                "title": "My Conversation",
                "meta": {"tags": ["important"], "user_notes": "This is a test"}
            }
        }


class ConversationResponse(BaseModel):
    """Response model for conversation data"""
    conversation_id: str
    workspace_id: Optional[str] = None
    is_hidden: bool
    created_at: dt.datetime
    updated_at: dt.datetime
    title: Optional[str] = None
    meta: dict = {}

    class Config:
        json_encoders = {
            dt.datetime: lambda v: v.isoformat()
        }


class ConversationSearchResult(BaseModel):
    conversation_id: str
    workspace_id: Optional[str] = None
    message_id: Optional[str] = None
    conversation_title: Optional[str] = None
    snippet: str
    role: Optional[str] = None
    created_at: Optional[dt.datetime] = None
    updated_at: Optional[dt.datetime] = None
    matched_on: Literal["message", "title"]
    rank: float = 0.0

    class Config:
        json_encoders = {
            dt.datetime: lambda v: v.isoformat()
        }


class ConversationSearchResponse(BaseModel):
    results: List[ConversationSearchResult]
    query: str
    total_count: int


class MessageFeedbackUpsertRequest(BaseModel):
    reaction: Optional[Literal["like", "dislike"]] = None
    comment: Optional[str] = None
    bug_report: Optional[str] = None
    meta: Optional[dict] = None


class MessageFeedbackResponse(BaseModel):
    feedback_id: Optional[str] = None
    workspace_id: Optional[str] = None
    conversation_id: str
    message_id: str
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    reaction: Optional[Literal["like", "dislike"]] = None
    comment: Optional[str] = None
    bug_report: Optional[str] = None
    meta: dict = {}
    created_at: Optional[dt.datetime] = None
    updated_at: Optional[dt.datetime] = None


class MessageFeedbackListResponse(BaseModel):
    feedback: List[MessageFeedbackResponse]
    total_count: int
    page: int
    page_size: int


class AdminConversationResponse(BaseModel):
    conversation_id: str
    workspace_id: Optional[str] = None
    title: Optional[str] = None
    is_hidden: bool = False
    created_at: Optional[dt.datetime] = None
    updated_at: Optional[dt.datetime] = None
    message_count: int = 0
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    user_email: Optional[str] = None

    class Config:
        json_encoders = {
            dt.datetime: lambda v: v.isoformat()
        }


class AdminConversationListResponse(BaseModel):
    conversations: List[AdminConversationResponse]
    total_count: int
    page: int
    page_size: int





# ============================================================
# Request Models
# ============================================================

class SendOTPRequest(BaseModel):
    """Request to send OTP to email"""
    email: EmailStr = Field(..., description="Email address to send OTP to")
    
    @validator('email')
    def email_lowercase(cls, v):
        return v.lower()


class VerifyOTPRequest(BaseModel):
    """Request to verify OTP"""
    email: EmailStr = Field(..., description="Email address")
    otp: str = Field(..., min_length=6, max_length=6, description="6-digit OTP code")
    
    @validator('email')
    def email_lowercase(cls, v):
        return v.lower()
    
    @validator('otp')
    def otp_numeric(cls, v):
        if not v.isdigit():
            raise ValueError("OTP must contain only digits")
        return v


class RefreshTokenRequest(BaseModel):
    """Request to refresh access token"""
    refresh_token: str = Field(..., description="Refresh token")


class GoogleCallbackRequest(BaseModel):
    """Google OAuth callback data"""
    code: str = Field(..., description="Authorization code from Google")
    state: Optional[str] = Field(None, description="State parameter for CSRF protection")


# ============================================================
# Response Models
# ============================================================

class TokenResponse(BaseModel):
    """Authentication token response"""
    access_token: str = Field(..., description="JWT access token")
    refresh_token: str = Field(..., description="JWT refresh token")
    token_type: str = Field(default="bearer", description="Token type")
    expires_in: int = Field(..., description="Access token expiration time in seconds")
    user: "UserResponse" = Field(..., description="User information")


class UserResponse(BaseModel):
    """User information response"""
    user_id: str
    email: str
    name: Optional[str] = None
    avatar_url: Optional[str] = None
    email_verified: bool
    is_active: bool
    is_admin: bool = False
    last_login_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class OTPResponse(BaseModel):
    """Response after sending OTP"""
    success: bool = Field(..., description="Whether OTP was sent successfully")
    message: str = Field(..., description="Status message")
    expires_in_minutes: Optional[int] = Field(None, description="OTP expiration time")


class GoogleAuthURLResponse(BaseModel):
    """Response with Google OAuth URL"""
    auth_url: str = Field(..., description="Google OAuth authorization URL")
    state: Optional[str] = Field(None, description="State parameter for CSRF protection")


class SessionInfo(BaseModel):
    """Session information"""
    session_id: str
    device_info: Dict[str, Any]
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    is_active: bool
    
    class Config:
        from_attributes = True


class SessionListResponse(BaseModel):
    """List of user sessions"""
    sessions: List[SessionInfo]
    total: int


class LogoutResponse(BaseModel):
    """Logout response"""
    success: bool
    message: str
    sessions_invalidated: int = 0


class AuthConfigResponse(BaseModel):
    """Authentication configuration for frontend"""
    auth_enabled: bool = Field(..., description="Whether authentication is enabled")
    providers: Dict[str, bool] = Field(..., description="Available auth providers")
    default_user: Optional[Dict[str, str]] = Field(None, description="Default user info when auth is disabled")


class AuthErrorResponse(BaseModel):
    """Error response for auth endpoints"""
    error: str = Field(..., description="Error message")
    detail: Optional[str] = Field(None, description="Detailed error information")
    code: Optional[str] = Field(None, description="Error code")


# ============================================================
# Update Models
# ============================================================

class UpdateProfileRequest(BaseModel):
    """Request to update user profile"""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    avatar_url: Optional[str] = Field(None, max_length=500)


class UpdateProfileResponse(BaseModel):
    """Response after updating profile"""
    success: bool
    message: str
    user: UserResponse


# Update forward references
TokenResponse.model_rebuild()
UserResponse.model_rebuild()






class StreamModes(str, Enum):
    updates = "updates"
    values = "values"
    messages = "messages"
    debug = "debug"


class RequestInput(BaseModel):
    thread_id: str  # Can be int or UUID string
    customer_id: Optional[int] = None
    workspace_id: Optional[str] = None
    user_id: Optional[str] = None
    messages: list[ChatMessage]
    stream_mode: StreamModes = StreamModes.values
    checkpoint_id: Optional[str] = None
    run_id: Optional[str] = None


class AbortRequest(BaseModel):
    trace_id: str
    workspace_id: Optional[str] = None


class ConversationRetrieveInput(BaseModel):
    conversation_id:  str
    agent_id: Optional[str] = None
    thread_id: Optional[str] = None
    customer_id: Optional[int] = None
    user_id: Optional[str] = None
    workspace_id: Optional[str] = None
    messages: Optional[list[str]] = None
    stream_mode: StreamModes = StreamModes.values
    checkpoint_id: Optional[str] = None


class StreamState(MessagesState):
    customer_id: NotRequired[int]  # = None
    user_id: NotRequired[str]  # = None
    workspace_id: NotRequired[str]  # = None
    thread_id: NotRequired[str]  # = None - can be UUID string or int
    schema_name: NotRequired[str]  # = None
    kind: NotRequired[str]  # = None
    messages: Annotated[list[BaseMessage], add_messages]
    question: NotRequired[BaseMessage]  # = None
    recursion_count: NotRequired[int]  # = 0 - make optional with default
    ui: Annotated[Sequence[AnyUIMessage], ui_message_reducer]
    remaining_steps: NotRequired[int]  # = None
    followup_questions: NotRequired[list[BaseMessage]]  # = None
    structured_response: NotRequired[Any]  # = None


class UpdateStateRequest(BaseModel):
    customer_id: Optional[int] = None
    user_id: Optional[str] = None
    thread_id: str
    workspace_id: Optional[str] = None
    message: Optional[str] = None
    message_display: str | None = None
    type: Literal["human", "ai"] = "ai"
    message_id: Optional[str] = None
    checkpoint_id: Optional[str] = None


class FileStore(BaseModel):
    __route__: ClassVar[str] = "/file-stores"

    model_config = ConfigDict(from_attributes=True)

    file_id: int
    workspace_id: str
    source: str
    source_reference: str
    file_type: str
    file_extension: str
    location: str
    location_reference: str
    created_at: datetime
    file_size: int
    is_active: bool = True
    updated_at: datetime
    meta: Dict[str, Any] = {}

    @computed_field
    @property
    def download_url(self) -> str:
        # Include the original filename in the URL for better file type detection
        filename = self.source_reference or f"file{self.file_extension}"
        # URL encode the filename to handle spaces and special characters
        encoded_filename = quote(filename, safe='')
        return urljoin(API_BASE_URL, f"file-stores/download/{self.file_id}/{encoded_filename}")


class MessageRole(str, Enum):
    system = "system"
    user = "user"
    assistant = "assistant"


class ChatMessage(BaseModel):
    role: MessageRole
    content: str
    name: Optional[str] = None
    refusal: Optional[str] = None
    annotations: Optional[List[Dict[str, Any]]] = []


class BaseAgentMessageRequest(AgentRequestBase):
    model: str = DEFAULT_AGENT_MODEL
    messages: List[ChatMessage]
    temperature: Optional[float] = Field(default=0, ge=0.0, le=1.0)
    max_tokens: Optional[int] = Field(default=None, ge=1)
    stream: Optional[bool] = False
    stop: Optional[Union[str, List[str]]] = None
    top_p: Optional[float] = Field(default=1.0, ge=0.0, le=1.0)
    frequency_penalty: Optional[float] = Field(default=0.0, ge=-2.0, le=2.0)
    presence_penalty: Optional[float] = Field(default=0.0, ge=-2.0, le=2.0)
    user: Optional[str] = None
    thread_id: Optional[str] = None
    response_format: Optional["StructuredOutputResponseFormat"] = None




class MemoryExtractionJobRequest(AgentRequestBase):
    source_request_id: str
    conversation_id: str
    trigger_type: str = "conversation_end"
    trigger_ref: Optional[str] = None
    trigger_agent_id: Optional[str] = None


class ConversationRequest(BaseAgentMessageRequest):
    pass


class ChatCompletionChoice(BaseModel):
    index: int
    message: ChatMessage
    logprobs: Optional[Dict[str, Any]] = None
    finish_reason: Optional[Literal["stop", "length", "content_filter"]] = None


class PromptTokensDetails(BaseModel):
    cached_tokens: int = 0
    audio_tokens: int = 0


class CompletionTokensDetails(BaseModel):
    reasoning_tokens: int = 0
    audio_tokens: int = 0
    accepted_prediction_tokens: int = 0
    rejected_prediction_tokens: int = 0


class ChatCompletionUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    prompt_tokens_details: Optional[PromptTokensDetails] = None
    completion_tokens_details: Optional[CompletionTokensDetails] = None


class ChatCompletionResponse(BaseModel):
    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int
    model: str
    choices: List[ChatCompletionChoice]
    usage: Optional[ChatCompletionUsage] = None
    service_tier: Optional[str] = "default"


class ChatCompletionStreamChoice(BaseModel):
    index: int
    delta: Dict[str, Any]
    logprobs: Optional[Dict[str, Any]] = None
    finish_reason: Optional[Literal["stop", "length", "content_filter"]] = None


class ChatCompletionStreamResponse(BaseModel):
    id: str
    object: Literal["chat.completion.chunk"] = "chat.completion.chunk"  
    created: int
    model: str
    choices: List[ChatCompletionStreamChoice]


# --- RBAC / admin users ---


class RolePermissionEntry(BaseModel):
    role: str
    resource: str
    action: str
    allowed: bool


class AccessControlMatrixPayload(BaseModel):
    entries: List[RolePermissionEntry]


class AdminUserMembershipItem(BaseModel):
    workspace_id: str
    workspace_name: Optional[str] = None
    role: str
    is_default: bool


class AdminUserTokenUsage(BaseModel):
    token_limit: int
    input_tokens_used: int = 0
    output_tokens_used: int = 0
    total_tokens_used: int = 0
    remaining_tokens: int = 0


class AdminUserListItem(BaseModel):
    user_id: str
    email: str
    name: Optional[str] = None
    is_active: bool
    memberships: List[AdminUserMembershipItem] = Field(default_factory=list)
    token_usage: AdminUserTokenUsage


class AdminUserDetail(BaseModel):
    user_id: str
    email: str
    name: Optional[str] = None
    is_active: bool
    email_verified: bool
    memberships: List[AdminUserMembershipItem] = Field(default_factory=list)
    token_usage: AdminUserTokenUsage


class AdminUserPatchRequest(BaseModel):
    name: Optional[str] = None
    is_active: Optional[bool] = None

