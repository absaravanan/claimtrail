import os
from datetime import datetime, UTC

from fastapi import APIRouter, status
from fastapi import HTTPException, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session
import redis

from cruds.db import get_db
from endpoints.schemas import SuccessResponse
from settings import REDIS_URL


router = APIRouter()


@router.get("/status", response_model=SuccessResponse[dict], status_code=status.HTTP_200_OK)
async def get_status(
    db: Session = Depends(get_db),
) -> SuccessResponse[dict]:
    """
    Endpoint to check the backend status.
    Returns basic information about the service status.
    """
    try:
        db.execute(text("SELECT 1"))
        db.commit()

        redis_client = redis.from_url(REDIS_URL)
        redis_client.ping()
        redis_client.close()

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
    data = {
        "status": "healthy",
        "timestamp": datetime.now(UTC).isoformat()
    }

    return SuccessResponse.create(
        data=data,
        message="All connections are healthy"
    )
