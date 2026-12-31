from fastapi import APIRouter, Depends

from endpoints import (
    status,
    agents,
    assets,
    documents,
    tools,
    skills,
    evals,
    admin_agents,
    callback,
    conversations,
    quick_prompts,
    me,
    notifications,
)
from utils.dependencies import get_business_api_user
from utils.rate_limit import check_default_user_rate_limit

_business_api_auth = [
    Depends(get_business_api_user),
    Depends(check_default_user_rate_limit),
]

api_router = APIRouter()
api_router.include_router(status.router, tags=["Status"])
api_router.include_router(callback.router, tags=["Callbacks"])
api_router.include_router(me.router, tags=["Me"])
api_router.include_router(assets.public_router, tags=["File Stores"])
api_router.include_router(
    assets.router,
    tags=["File Stores"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    documents.router,
    tags=["Documents"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    conversations.router,
    tags=["Conversations"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    agents.router,
    tags=["Agents"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    skills.router,
    tags=["Skills"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    quick_prompts.router,
    tags=["Quick Prompts"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    evals.router,
    tags=["Evals"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    admin_agents.router,
    tags=["Agents"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    tools.router,
    tags=["Tools"],
    dependencies=_business_api_auth,
)
api_router.include_router(
    notifications.router,
    tags=["Notifications"],
    dependencies=_business_api_auth,
)

from endpoints.research import router as research_router
api_router.include_router(research_router, tags=["Research"])

from endpoints.patent_research import router as patent_research_router
api_router.include_router(patent_research_router)
