import sys
import signal
import asyncio
import logging
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    stream=sys.stdout,
)

# LangChain reads LANGCHAIN_DEBUG and LANGCHAIN_VERBOSE env vars automatically
# Just ensure they're set before importing langchain modules
if os.getenv("LANGCHAIN_DEBUG", "").lower() == "true":
    logging.getLogger("langchain").setLevel(logging.DEBUG)

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import httpx
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

import settings
from endpoints.base import api_router
from endpoints.auth import router as auth_router
from endpoints.schemas import ErrorResponse, ErrorDetail
from services.knowledge_mirror import ensure_knowledge_mirror_root
from services.skills import (
    ensure_seeded_skills,
    initialize_skill_definition_cache,
)
from services.agents import (
    ensure_seeded_agents,
    initialize_agent_definition_cache,
)
from utils.rate_limit import limiter
import warnings

from settings import HOSTNAME, FRONTEND_URL, CHAT_WIDGET_URL, CORS_ORIGINS, CORS_ORIGIN_REGEX
from settings import AGENT_DATA_DIR, CONVERSATIONS_DIR, AGENT_KNOWLEDGE_DIR, storage_layout_overrides

# Suppress Pydantic V2 deprecation warnings
warnings.filterwarnings("ignore", message=".*__fields__.*")

logger = logging.getLogger(__name__)

# Log authentication mode on startup
if settings.AUTH_ENABLED:
    logger.info("🔐 Authentication is ENABLED")
else:
    logger.warning(
        "⚠️  Authentication is DISABLED - All endpoints are public! "
        f"Using default user: {settings.DEFAULT_USER_EMAIL} (ID: {settings.DEFAULT_USER_ID})"
    )

# Legacy polling services (agent jobs, evals) run in the API by
# default; set BACKGROUND_SERVICES=worker to move them into worker.py.
RUN_BACKGROUND_IN_API = os.getenv("BACKGROUND_SERVICES", "api").lower() != "worker"

# Global shutdown event for graceful cleanup
shutdown_event = asyncio.Event()


def setup_signal_handlers():
    """Setup signal handlers for graceful shutdown during development"""
    def signal_handler(signum, frame):
        logger.info(f"Received signal {signum}, initiating graceful shutdown...")
        shutdown_event.set()
    
    # Handle common signals that trigger reloads
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGUSR1'):  # Unix only
        signal.signal(signal.SIGUSR1, signal_handler)


async def cleanup_connections():
    """Cleanup all active connections and background tasks"""
    try:
        # Import here to avoid circular imports
        from services.sse_manager import sse_manager
        from services.message_queue import message_queue_service
        
        logger.info("Cleaning up SSE connections...")
        # Force close all SSE connections
        async with sse_manager._lock:
            for conversation_id, connections in list(sse_manager.connections.items()):
                for connection in list(connections):
                    connection.disconnect()
                    # Send a final message to close the connection gracefully
                    try:
                        await connection.send_message({
                            "type": "server_shutdown",
                            "message": "Server is restarting..."
                        })
                    except:
                        pass
            sse_manager.connections.clear()
        
        logger.info("Stopping message queue service...")
        await message_queue_service.stop()
        
        # Give connections time to close gracefully
        await asyncio.sleep(0.5)
        
    except Exception as e:
        logger.error(f"Error during cleanup: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Setup signal handlers for development reloading
    # Uvicorn owns shutdown signal handling.
    
    try:
        # Initialize SSE manager
        from services.sse_manager import sse_manager
        await sse_manager.initialize()
        logger.info("SSE manager initialized")
        
        # Start the message queue service
        from services.message_queue import message_queue_service
        await message_queue_service.start()
        logger.info("Message queue service started")

        if RUN_BACKGROUND_IN_API:
            from services.agent_jobs import agent_job_service
            await agent_job_service.start()
            logger.info("Agent job service started")

            from services.evals import eval_service
            await eval_service.start()
            logger.info("Eval service started")
        else:
            logger.info("Background services run in the worker container (BACKGROUND_SERVICES=worker)")

        seeded_skills = ensure_seeded_skills()
        logger.info(
            "Seeded skills created=%s updated=%s assignment_updates=%s",
            seeded_skills.get("created", 0),
            seeded_skills.get("updated", 0),
            seeded_skills.get("assignment_updates", 0),
        )
        initialize_skill_definition_cache()
        logger.info("Skill definition cache initialized")
        seeded_agents = ensure_seeded_agents()
        logger.info(
            "Seeded agents created=%s updated=%s assignment_updates=%s tool_catalog_created=%s tool_catalog_updated=%s",
            seeded_agents.get("created", 0),
            seeded_agents.get("updated", 0),
            seeded_agents.get("assignment_updates", 0),
            seeded_agents.get("tool_catalog_created", 0),
            seeded_agents.get("tool_catalog_updated", 0),
        )
        initialize_agent_definition_cache()
        logger.info("Agent definition cache initialized")

        ensure_knowledge_mirror_root()
        logger.info("Knowledge mirror root initialized")
        logger.info(
            "Agent data layout root=%s conversations=%s knowledge=%s",
            AGENT_DATA_DIR,
            CONVERSATIONS_DIR,
            AGENT_KNOWLEDGE_DIR,
        )
        overrides = storage_layout_overrides()
        if overrides["conversations_override"] or overrides["knowledge_override"]:
            logger.warning(
                "Using storage path overrides relative to AGENT_DATA_DIR: %s",
                overrides,
            )
    except Exception as e:
        logger.error(f"Startup error: {str(e)}")
        raise
    
    yield
    
    try:
        # Shutdown SSE manager
        from services.sse_manager import sse_manager
        await sse_manager.shutdown()
        logger.info("SSE manager shutdown")

        if RUN_BACKGROUND_IN_API:
            from services.agent_jobs import agent_job_service
            await agent_job_service.stop()
            logger.info("Agent job service stopped")

            from services.evals import eval_service
            await eval_service.stop()
            logger.info("Eval service stopped")

        
        # Cleanup all connections and background tasks
        await cleanup_connections()
        logger.info("Graceful shutdown completed")
    except Exception as e:
        logger.error(f"Shutdown error: {str(e)}")


API_V1_PREFIX = "/api/v1"


app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{API_V1_PREFIX}/openapi.json",
    lifespan=lifespan,
    responses={
        422: {
            "model": ErrorResponse,
            "description": "Validation Error"
        },
        400: {
            "model": ErrorResponse,
            "description": "Bad Request"
        }
    }
)

# Rate limiting (must be registered before CORS so it runs after CORS in the stack)
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)

# Add CORS middleware
_cors_origins = [
    *CORS_ORIGINS,
    FRONTEND_URL, HOSTNAME,
    CHAT_WIDGET_URL,
]
_cors_origin_regex = CORS_ORIGIN_REGEX or None
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in _cors_origins if o],
    allow_origin_regex=_cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exceeded_handler(request, exc):
    error_resp = ErrorResponse.create(
        code=429,
        message=f"Rate limit exceeded: {exc.detail}",
        status="RATE_LIMITED",
    )
    retry_after = getattr(exc, "retry_after", None)
    headers = {"Retry-After": str(retry_after)} if retry_after else {}
    return JSONResponse(
        content=error_resp.model_dump(), status_code=429, headers=headers
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    error_resp = ErrorResponse.create(
        code=exc.status_code,
        message=exc.detail
    )
    return JSONResponse(content=error_resp.model_dump(), status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    error_details = []
    for error in exc.errors():
        loc = " -> ".join(str(x) for x in error["loc"])
        error_details.append(
            ErrorDetail(
                message=error['msg'],
                domain="validation",
                reason=error['type'],
                location=loc
            )
        )
    
    error_resp = ErrorResponse.create(
        code=400,
        message="Invalid request payload",
        status="INVALID_ARGUMENT",
        details=error_details
    )
    return JSONResponse(
        content=error_resp.model_dump(), 
        status_code=400
    )


app.include_router(auth_router, prefix=API_V1_PREFIX, tags=["Authentication"])
app.include_router(auth_router, tags=["Authentication"], include_in_schema=False)
app.include_router(api_router, prefix=API_V1_PREFIX)


