# import os
from datetime import datetime
# from threading import Lock
# from typing import Optional, List
from typing import Optional, Dict, Any, List as TypingList
from pydantic import BaseModel, Field

from sqlalchemy import (
    ARRAY,
    Column,
    Integer,
    BigInteger,
    String,
    ForeignKey,
    TIMESTAMP,
    Text,
    Boolean,
    Enum,
    UniqueConstraint,
    Table,
    Float,
    Date,
    Index,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
# from langchain.embeddings import init_embeddings

# from sqlalchemy.ext.declarative import declarative_base
from langgraph.store.postgres import PostgresStore
from psycopg import Connection
from sqlalchemy.orm import relationship
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from sqlalchemy.orm import DeclarativeBase

# from sqlalchemy import Sequence
from settings import DATABASE_URL
import enum
from utils.models import cached_embeddings
from fastapi import FastAPI


connection_kwargs = {
    "autocommit": True,
    "prepare_threshold": 0,
}


def create_database_if_not_exists(database_url, db_name):
    """Create database if it doesn't exist"""
    # Extract database name and connection details
    from urllib.parse import urlparse

    parsed_url = urlparse(database_url)
    db_name = database_url.split("/")[-1]
    print("DATABASE NAME: ", db_name)
    # Connection URL without database name
    connection_url = (
        f"{parsed_url.scheme}://{parsed_url.username}:{parsed_url.password}"
        f"@{parsed_url.hostname}:{parsed_url.port}/postgres"
    )
    engine = create_engine(connection_url)
    with engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        # Check if database exists
        result = conn.execute(
            text(f"SELECT 1 FROM pg_catalog.pg_database WHERE datname = '{db_name}'")
        ).scalar()
        # Create database if it doesn't exist
        if not result:
            conn.execute(text(f"CREATE DATABASE {db_name}"))
    return create_engine(database_url)


# Create database if not exists
engine = create_engine(
    DATABASE_URL, 
    pool_size=10, 
    max_overflow=20,
    pool_pre_ping=True,  # Test connections before using them
    pool_recycle=300,    # Recycle connections every 5 minutes (before PostgreSQL's idle timeout)
    pool_timeout=30,     # Wait up to 30 seconds for a connection
    pool_reset_on_return='rollback',  # Explicitly set reset behavior
    connect_args={
        'connect_timeout': 10,  # Connection timeout in seconds
        'keepalives': 1,        # Enable TCP keepalives
        'keepalives_idle': 30,  # Start keepalives after 30s of inactivity
        'keepalives_interval': 10,  # Send keepalive every 10s
        'keepalives_count': 5   # Drop connection after 5 failed keepalives
    }
)


# Add event listener to handle stale connection cleanup gracefully
@event.listens_for(engine, "handle_error")
def handle_db_error(context):
    """Handle database errors, particularly for stale connections."""
    import logging
    logger = logging.getLogger(__name__)
    
    if context.connection is not None:
        # Check if it's a connection error that should invalidate the connection
        if context.is_disconnect:
            logger.warning(f"Database connection was disconnected: {context.original_exception}")
            # The connection will be automatically invalidated by SQLAlchemy
            context.invalidate_pool_on_disconnect = True


# Add event listener to handle connection checkin gracefully
@event.listens_for(engine, "checkin")
def handle_checkin(dbapi_connection, connection_record):
    """
    Handle connection checkin - check if connection is alive before pool tries reset.
    This prevents the 'server closed connection unexpectedly' error during pool reset.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        # Check if connection is alive with a lightweight query
        cursor = dbapi_connection.cursor()
        cursor.execute("SELECT 1")
        cursor.close()
        # Must rollback to close the implicit transaction started by SELECT 1
        # Otherwise pool_pre_ping fails with "set_session cannot be used inside a transaction"
        dbapi_connection.rollback()
    except Exception as e:
        # Connection is dead, mark it for removal from the pool
        # This prevents the pool's reset (rollback) from failing
        logger.warning(f"Connection invalid during checkin, invalidating: {e}")
        connection_record.invalidate()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base = declarative_base()


# supercedes above according to https://docs.sqlalchemy.org/en/14/orm/extensions/declarative/api.html
class Base(
    DeclarativeBase,
):

    def to_json(self):
        """Convert model to JSON serializable dictionary."""
        result = {}
        for column in self.__table__.columns:
            value = getattr(self, column.name)
            # Handle non-serializable types like datetime
            if isinstance(value, datetime):
                value = value.isoformat()
            result[column.name] = value
        return result


# Not a local pytest run
# if os.environ.get("BACKEND_TMP_DST_DIR", None) == "True":
#     Base.metadata.create_all(bind=engine)


def get_postgres_store():
    """Get or create postgres store with connection management."""
    global _postgres_store, _postgres_conn
    
    # Check if connection exists and is valid
    needs_reconnect = False
    if _postgres_conn is None or _postgres_conn.closed:
        needs_reconnect = True
    else:
        # Test if connection is still alive
        try:
            # Try a simple query to test connection
            cursor = _postgres_conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
        except Exception:
            # Connection is dead, need to reconnect
            needs_reconnect = True
            try:
                if _postgres_conn and not _postgres_conn.closed:
                    _postgres_conn.close()
            except Exception:
                pass
            _postgres_conn = None
            _postgres_store = None
    
    if needs_reconnect:
        try:
            _postgres_conn = Connection.connect(DATABASE_URL, **connection_kwargs)
            _postgres_store = PostgresStore(
                _postgres_conn,
                index={
                    "dims": 1536,
                    "embed": cached_embeddings("text-embedding-3-small"),
                },
            )
            _postgres_store.setup()
        except Exception as e:
            # If connection fails, log and raise
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Failed to connect to PostgresStore: {e}")
            raise
    
    return _postgres_store


# Initialize global variables
_postgres_conn = None
_postgres_store = None

# Create initial connection (will be created on first use)
# postgres_store = get_postgres_store()


class SkillScopeType(enum.Enum):
    GLOBAL = "global"
    USER = "user"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class Workspaces(Base):
    """Deprecated compatibility model while workspace call sites are removed."""

    __tablename__ = "workspaces"
    workspace_id = Column(String, primary_key=True, index=True)
    workspace_name = Column(String, nullable=False)
    customer_id = Column(Integer, nullable=True)
    owner_id = Column(Integer, nullable=False)
    description = Column(Text)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now)
    updated_at = Column(TIMESTAMP, default=datetime.now)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")


class SkillAssignmentType(enum.Enum):
    DEFAULT_LOAD = "default_load"
    ALLOW = "allow"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class Skill(Base):
    __tablename__ = "skills"

    skill_id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    slug = Column(String, nullable=False, index=True)
    summary = Column(Text, nullable=False, default="")
    content = Column(Text, nullable=False)
    scope_type = Column(
        Enum(SkillScopeType), nullable=False, default=SkillScopeType.USER
    )
    workspace_id = Column(String, nullable=True, index=True)
    user_id = Column(String, nullable=True, index=True)
    created_by = Column(String, nullable=True, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    is_public = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_skills_scope_lookup",
            "scope_type",
            "workspace_id",
            "user_id",
            "is_active",
        ),
    )


class QuickPromptScopeType(enum.Enum):
    GLOBAL = "global"
    USER = "user"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class QuickPrompt(Base):
    __tablename__ = "quick_prompts"

    quick_prompt_id = Column(String, primary_key=True, index=True)
    title = Column(String, nullable=False)
    text = Column(Text, nullable=False)
    icon = Column(String, nullable=True)
    scope_type = Column(
        Enum(QuickPromptScopeType), nullable=False, default=QuickPromptScopeType.USER
    )
    user_id = Column(String, nullable=True, index=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_quick_prompts_scope_lookup",
            "scope_type",
            "user_id",
            "is_active",
            "sort_order",
        ),
    )


class SkillAgentAssignment(Base):
    __tablename__ = "skill_agent_assignments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    skill_id = Column(
        String, ForeignKey("skills.skill_id"), nullable=False, index=True
    )
    agent_id = Column(String, nullable=False, index=True)
    assignment_type = Column(Enum(SkillAssignmentType), nullable=False, index=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        UniqueConstraint(
            "skill_id",
            "agent_id",
            "assignment_type",
            name="uq_skill_agent_assignment",
        ),
        Index(
            "idx_skill_agent_assignment_lookup",
            "agent_id",
            "assignment_type",
            "skill_id",
        ),
    )


class EvalRunStatus(enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class EvalPromptRunStatus(enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class EvalDefinition(Base):
    __tablename__ = "evals"

    eval_id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=False, default="", server_default="")
    agent_id = Column(String, nullable=False, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    created_by = Column(String, nullable=True, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_evals_workspace_lookup",
            "workspace_id",
            "is_active",
            "updated_at",
        ),
    )


class EvalPrompt(Base):
    __tablename__ = "eval_prompts"

    prompt_id = Column(String, primary_key=True, index=True)
    eval_id = Column(String, ForeignKey("evals.eval_id"), nullable=False, index=True)
    position = Column(Integer, nullable=False, default=0)
    name = Column(String, nullable=True)
    prompt_text = Column(Text, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        UniqueConstraint("eval_id", "position", name="uq_eval_prompts_eval_position"),
        Index("idx_eval_prompts_lookup", "eval_id", "position"),
    )


class EvalRun(Base):
    __tablename__ = "eval_runs"

    run_id = Column(String, primary_key=True, index=True)
    eval_id = Column(String, ForeignKey("evals.eval_id"), nullable=False, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    started_by = Column(String, nullable=True, index=True)
    agent_id = Column(String, nullable=False, index=True)
    status = Column(
        Enum(EvalRunStatus),
        nullable=False,
        default=EvalRunStatus.PENDING,
        server_default=EvalRunStatus.PENDING.name,
        index=True,
    )
    worker_count = Column(Integer, nullable=False, default=1, server_default="1")
    total_prompts = Column(Integer, nullable=False, default=0, server_default="0")
    pending_prompt_count = Column(
        Integer, nullable=False, default=0, server_default="0"
    )
    completed_prompt_count = Column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_prompt_count = Column(
        Integer, nullable=False, default=0, server_default="0"
    )
    started_at = Column(TIMESTAMP, nullable=True)
    completed_at = Column(TIMESTAMP, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_eval_runs_lookup",
            "eval_id",
            "status",
            "created_at",
        ),
        Index(
            "idx_eval_runs_workspace_lookup",
            "workspace_id",
            "status",
            "created_at",
        ),
    )


class EvalPromptRun(Base):
    __tablename__ = "eval_prompt_runs"

    prompt_run_id = Column(String, primary_key=True, index=True)
    run_id = Column(
        String, ForeignKey("eval_runs.run_id"), nullable=False, index=True
    )
    prompt_id = Column(
        String, ForeignKey("eval_prompts.prompt_id"), nullable=False, index=True
    )
    conversation_id = Column(String, nullable=True, index=True)
    request_id = Column(String, nullable=True, index=True)
    position = Column(Integer, nullable=False, default=0)
    prompt_name = Column(String, nullable=True)
    prompt_text = Column(Text, nullable=False)
    status = Column(
        Enum(EvalPromptRunStatus),
        nullable=False,
        default=EvalPromptRunStatus.PENDING,
        server_default=EvalPromptRunStatus.PENDING.name,
        index=True,
    )
    final_output = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(TIMESTAMP, nullable=True)
    completed_at = Column(TIMESTAMP, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        UniqueConstraint("run_id", "prompt_id", name="uq_eval_prompt_runs_run_prompt"),
        Index(
            "idx_eval_prompt_runs_lookup",
            "run_id",
            "status",
            "position",
        ),
    )


class AgentRuntimeKind(enum.Enum):
    SUPERVISOR = "supervisor"
    DIRECT = "direct"
    BROWSER = "browser"
    MEMORY_EXTRACTION = "memory_extraction"
    STRUCTURED_FOLLOWUP = "structured_followup"
    STRUCTURED_TITLE = "structured_title"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class ToolCatalogType(enum.Enum):
    LOCAL = "local"
    MCP = "mcp"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class AgentDefinition(Base):
    __tablename__ = "agents"

    agent_id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    slug = Column(String, nullable=False, index=True)
    description = Column(Text, nullable=False, default="")
    prompt = Column(Text, nullable=False)
    runtime_kind = Column(
        Enum(AgentRuntimeKind), nullable=False, default=AgentRuntimeKind.DIRECT
    )
    request_model_key = Column(String, nullable=False, default="conversation")
    message_name = Column(String, nullable=False)
    structured_response_key = Column(String, nullable=True)
    structured_response_source_key = Column(String, nullable=True)
    structured_response_default = Column(JSONB, nullable=True)
    allow_background_run = Column(Boolean, default=False, nullable=False)
    show_in_supervisor = Column(Boolean, default=True, nullable=False)
    created_by = Column(String, nullable=True, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    is_public = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_agents_runtime_lookup",
            "runtime_kind",
            "show_in_supervisor",
            "is_active",
        ),
    )


class ToolCatalog(Base):
    __tablename__ = "tool_catalog"

    tool_id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=False, default="")
    tool_type = Column(
        Enum(ToolCatalogType), nullable=False, default=ToolCatalogType.LOCAL
    )
    source_key = Column(String, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index("idx_tool_catalog_type_lookup", "tool_type", "is_active"),
    )


class AgentToolAssignment(Base):
    __tablename__ = "agent_tool_assignments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(
        String, ForeignKey("agents.agent_id"), nullable=False, index=True
    )
    tool_id = Column(
        String, ForeignKey("tool_catalog.tool_id"), nullable=False, index=True
    )
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        UniqueConstraint(
            "agent_id",
            "tool_id",
            name="uq_agent_tool_assignment",
        ),
        Index(
            "idx_agent_tool_assignment_lookup",
            "agent_id",
            "tool_id",
        ),
    )


class DocumentRecord(Base):
    __tablename__ = "documents"
    data_id = Column(Integer, primary_key=True, index=True)
    workspace_id = Column(String, nullable=True)
    source = Column(String)
    file_id = Column(Integer)
    schema_name = Column(String)
    table_name = Column(String)
    table_name_synonyms = Column(ARRAY(String))
    source_file_name = Column(String)
    file_type = Column(String)
    title = Column(String)
    description = Column(Text)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now)
    updated_at = Column(TIMESTAMP, default=datetime.now)
    data_size = Column(Integer)
    content_output_file = Column(String)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")


class FileRecord(Base):
    __tablename__ = "files"
    file_id = Column(Integer, primary_key=True, index=True)
    workspace_id = Column(String, nullable=True)
    source = Column(String)
    source_reference = Column(String)
    location = Column(String)
    location_reference = Column(String)
    file_type = Column(String)
    file_extension = Column(String)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now)
    updated_at = Column(TIMESTAMP, default=datetime.now)
    file_size = Column(Integer)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")


class MessageRequestStatus(enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing" 
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class MemoryScopeType(enum.Enum):
    USER = "user"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class MemoryType(enum.Enum):
    PROFILE = "profile"
    PREFERENCE = "preference"
    EVENT = "event"
    RELATIONSHIP = "relationship"
    TASK_FACT = "task_fact"
    CONSTRAINT = "constraint"
    OTHER = "other"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class MemoryStatus(enum.Enum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    DELETED = "deleted"
    AMBIGUOUS = "ambiguous"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class AgentJobStatus(enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"

    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class MessageRequests(Base):
    __tablename__ = "message_requests"
    request_id = Column(String, primary_key=True, index=True)
    conversation_id = Column(String, nullable=False, index=True)
    workspace_id = Column(String, nullable=True)
    user_message = Column(Text, nullable=False)
    messages = Column(JSONB, nullable=True, default=None)
    status = Column(Enum(MessageRequestStatus), nullable=False, default=MessageRequestStatus.PENDING)
    additional_kwargs = Column(JSONB, nullable=True, default=None)
    error_message = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now)
    updated_at = Column(TIMESTAMP, default=datetime.now)
    processed_at = Column(TIMESTAMP, nullable=True)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")


class Conversations(Base):
    __tablename__ = "conversations"
    conversation_id = Column(String, primary_key=True, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    is_hidden = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now)
    updated_at = Column(TIMESTAMP, default=datetime.now, onupdate=datetime.now)
    title = Column(String, nullable=True)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")
    has_unread_response = Column(Boolean, default=False, nullable=False, server_default="false")


class ConversationMessages(Base):
    __tablename__ = "conversation_messages"
    message_id = Column(String, primary_key=True, index=True)
    conversation_id = Column(String, ForeignKey('conversations.conversation_id'), nullable=False, index=True)
    request_id = Column(String, ForeignKey('message_requests.request_id'), nullable=True)
    type = Column(String, nullable=True)  # 'connected' or 'message' or 'reasoning' or 'processing_complete' or 'processing_error'
    role = Column(String, nullable=False)  # 'user' or 'assistant'
    content = Column(Text, nullable=False)
    additional_kwargs = Column(JSONB, nullable=True, default=None)
    is_hidden = Column(Boolean, default=False, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now)
    updated_at = Column(TIMESTAMP, default=datetime.now)
    title = Column(String, nullable=True)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")


class AgentMemory(Base):
    __tablename__ = "agent_memories"

    memory_id = Column(String, primary_key=True, index=True)
    scope_type = Column(Enum(MemoryScopeType), nullable=False, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    user_id = Column(String, nullable=True, index=True)
    memory_type = Column(Enum(MemoryType), nullable=False, index=True)
    title = Column(String, nullable=False, default="")
    summary = Column(Text, nullable=False, default="", server_default="")
    content = Column(Text, nullable=False)
    context = Column(Text, nullable=False, default="", server_default="")
    source = Column(String, nullable=True)
    dedupe_key = Column(String, nullable=True, index=True)
    confidence = Column(Float, nullable=False, default=0.5, server_default="0.5")
    status = Column(
        Enum(MemoryStatus),
        nullable=False,
        default=MemoryStatus.ACTIVE,
        server_default=MemoryStatus.ACTIVE.name,
        index=True,
    )
    valid_at = Column(TIMESTAMP, nullable=True)
    expires_at = Column(TIMESTAMP, nullable=True)
    source_conversation_id = Column(String, nullable=True, index=True)
    source_request_id = Column(String, nullable=True, index=True)
    source_trace_id = Column(String, nullable=True, index=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_agent_memories_scope_status",
            "scope_type",
            "workspace_id",
            "user_id",
            "status",
            "updated_at",
        ),
        Index(
            "idx_agent_memories_dedupe_scope",
            "scope_type",
            "workspace_id",
            "user_id",
            "dedupe_key",
        ),
    )


class AgentTrace(Base):
    __tablename__ = "agent_traces"

    request_id = Column(
        String, ForeignKey("message_requests.request_id"), primary_key=True, index=True
    )
    conversation_id = Column(
        String, ForeignKey("conversations.conversation_id"), nullable=False, index=True
    )
    workspace_id = Column(String, nullable=True, index=True)
    user_id = Column(String, nullable=True, index=True)
    agent_id = Column(String, nullable=True, index=True)
    payload = Column(JSONB, nullable=False, default={}, server_default="{}")
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index(
            "idx_agent_traces_conversation_request",
            "conversation_id",
            "request_id",
        ),
    )


class UserTokenCredit(Base):
    __tablename__ = "user_token_credits"

    user_id = Column(String, primary_key=True, index=True)
    token_limit = Column(BigInteger, nullable=False)
    input_tokens_used = Column(BigInteger, nullable=False, default=0, server_default="0")
    output_tokens_used = Column(BigInteger, nullable=False, default=0, server_default="0")
    total_tokens_used = Column(BigInteger, nullable=False, default=0, server_default="0")
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")


class LLMTokenUsageEvent(Base):
    __tablename__ = "llm_token_usage_events"

    event_id = Column(String, primary_key=True, index=True)
    user_id = Column(String, nullable=False, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    conversation_id = Column(String, nullable=True, index=True)
    request_id = Column(String, nullable=True, index=True)
    agent_id = Column(String, nullable=True, index=True)
    model = Column(String, nullable=True)
    provider = Column(String, nullable=True)
    input_tokens = Column(BigInteger, nullable=False, default=0, server_default="0")
    output_tokens = Column(BigInteger, nullable=False, default=0, server_default="0")
    total_tokens = Column(BigInteger, nullable=False, default=0, server_default="0")
    raw_usage = Column(JSONB, nullable=False, default={}, server_default="{}")
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        Index("idx_llm_token_usage_request", "request_id"),
        Index(
            "idx_llm_token_usage_conversation_request",
            "conversation_id",
            "request_id",
        ),
    )


class AgentJob(Base):
    __tablename__ = "agent_jobs"

    job_id = Column(String, primary_key=True, index=True)
    agent_id = Column(String, nullable=False, index=True)
    job_type = Column(String, nullable=False, default="agent_invoke")
    trigger_type = Column(String, nullable=False, index=True)
    trigger_ref = Column(String, nullable=True, index=True)
    request_payload = Column(JSONB, nullable=False, default={}, server_default="{}")
    result_payload = Column(JSONB, nullable=True, default=None)
    status = Column(
        Enum(AgentJobStatus),
        nullable=False,
        default=AgentJobStatus.PENDING,
        server_default=AgentJobStatus.PENDING.name,
        index=True,
    )
    attempts_count = Column(Integer, nullable=False, default=0, server_default="0")
    scheduled_for = Column(TIMESTAMP, nullable=True, index=True)
    processed_at = Column(TIMESTAMP, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        UniqueConstraint(
            "agent_id",
            "trigger_type",
            "trigger_ref",
            name="uq_agent_jobs_trigger_ref",
        ),
        Index(
            "idx_agent_jobs_status_schedule",
            "status",
            "scheduled_for",
            "created_at",
        ),
    )










class MessageFeedback(Base):
    __tablename__ = "message_feedback"

    feedback_id = Column(String, primary_key=True, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    conversation_id = Column(
        String,
        ForeignKey("conversations.conversation_id"),
        nullable=False,
        index=True,
    )
    message_id = Column(
        String,
        ForeignKey("conversation_messages.message_id"),
        nullable=False,
        index=True,
    )
    user_id = Column(String, nullable=False, index=True)
    reaction = Column(String, nullable=True)  # "like" | "dislike" | None
    comment = Column(Text, nullable=True)
    bug_report = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(
        TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False
    )
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")

    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "message_id",
            "user_id",
            name="uq_message_feedback_user_message",
        ),
        Index(
            "idx_message_feedback_conv_msg",
            "conversation_id",
            "message_id",
        ),
    )


class CallbackStatus(enum.Enum):
    """Status of the callback"""
    PENDING = "pending"
    RECEIVED = "received"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    
    def __str__(self):
        return self.value

    @property
    def value(self):
        return self._value_

    def __repr__(self):
        return self.value


class CallbackRecords(Base):
    """Database model for storing callback data from async APIs"""
    __tablename__ = "callback_records"
    
    callback_id = Column(String, primary_key=True, index=True)
    source_api = Column(String, nullable=False, index=True)  # Which API sent this callback
    callback_url = Column(String, nullable=True)  # The URL that was called
    status = Column(Enum(CallbackStatus), nullable=False, default=CallbackStatus.PENDING, index=True)
    
    # Request data
    request_payload = Column(JSONB, nullable=True, default={})
    request_headers = Column(JSONB, nullable=True, default={})
    
    # Response/Result data
    response_payload = Column(JSONB, nullable=True, default={})
    error_message = Column(Text, nullable=True)
    
    # Metadata
    workspace_id = Column(String, nullable=True, index=True)
    correlation_id = Column(String, nullable=True, index=True)  # For tracking related requests
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")
    
    # Timestamps
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    received_at = Column(TIMESTAMP, nullable=True)
    updated_at = Column(TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False)
    completed_at = Column(TIMESTAMP, nullable=True)


def get_db():
    """Get database session with proper error handling for stale connections."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        # Rollback on any exception to ensure clean state
        try:
            db.rollback()
        except Exception:
            pass  # Connection might already be dead, ignore rollback errors
        raise
    finally:
        try:
            db.close()
        except Exception:
            pass  # Ignore close errors on dead connections


# Create all tables
def init_db():
    Base.metadata.create_all(bind=engine)