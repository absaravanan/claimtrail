import uuid
from datetime import datetime
from typing import Optional, Dict, Any
from fastapi import APIRouter, status, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from cruds.db import get_db, CallbackRecords, CallbackStatus
from endpoints.schemas import SuccessResponse, PaginatedResponse


# ==================== Pydantic Models ====================

class CallbackCreate(BaseModel):
    """Model for creating a new callback record"""
    source_api: str = Field(..., description="Name/identifier of the source API")
    workspace_id: Optional[str] = Field(None, description="Workspace ID for grouping callbacks")
    correlation_id: Optional[str] = Field(None, description="Correlation ID for tracking related requests")
    initial_payload: Optional[Dict[str, Any]] = Field(default={}, description="Initial request payload")
    meta: Optional[Dict[str, Any]] = Field(default={}, description="Additional metadata")


class CallbackResponse(BaseModel):
    """Model for callback response"""
    callback_id: str
    source_api: str
    callback_url: Optional[str]
    status: str
    request_payload: Dict[str, Any]
    response_payload: Dict[str, Any]
    error_message: Optional[str]
    workspace_id: Optional[str]
    correlation_id: Optional[str]
    meta: Dict[str, Any]
    created_at: datetime
    received_at: Optional[datetime]
    updated_at: datetime
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True


class CallbackStatusUpdate(BaseModel):
    """Model for updating callback status"""
    status: CallbackStatus
    response_payload: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None


# ==================== API Router ====================

router = APIRouter()


# ==================== Endpoints ====================

@router.post("/callbacks/register", response_model=SuccessResponse[Dict[str, str]])
def register_callback(
    data: CallbackCreate,
    db: Session = Depends(get_db),
) -> SuccessResponse[Dict[str, str]]:
    """
    Register a new callback and get a unique callback URL.
    
    Use this endpoint to:
    1. Create a callback record before making an async API call
    2. Get a unique callback URL to provide to the external API
    3. The external API will POST results to this URL when done
    """
    callback_id = str(uuid.uuid4())
    
    # Generate callback URL
    from settings import BASE_URL
    callback_url = f"{BASE_URL}/callbacks/receive/{callback_id}"
    
    # Create callback record
    callback_record = CallbackRecords(
        callback_id=callback_id,
        source_api=data.source_api,
        callback_url=callback_url,
        status=CallbackStatus.PENDING,
        request_payload=data.initial_payload or {},
        workspace_id=data.workspace_id,
        correlation_id=data.correlation_id,
        meta=data.meta or {},
        created_at=datetime.now(),
    )
    
    db.add(callback_record)
    db.commit()
    db.refresh(callback_record)
    
    return SuccessResponse.create(
        data={
            "callback_id": callback_id,
            "callback_url": callback_url,
            "status": str(CallbackStatus.PENDING),
        },
        message="Callback registered successfully. Provide callback_url to the external API."
    )


@router.post("/callbacks/receive/{callback_id}", response_model=SuccessResponse[Dict[str, str]])
def receive_callback(
    callback_id: str,
    data: Dict[str, Any],
    db: Session = Depends(get_db),
) -> SuccessResponse[Dict[str, str]]:
    """
    Receive callback data from external APIs.
    
    This endpoint accepts ANY JSON data without validation and stores the full payload.
    The external API should POST the results to the callback_url received during registration.
    """
    # Find callback record
    callback_record = db.query(CallbackRecords).filter(
        CallbackRecords.callback_id == callback_id
    ).first()
    
    if not callback_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Callback with ID {callback_id} not found"
        )
    
    # Store the full payload as-is
    callback_record.response_payload = data
    callback_record.received_at = datetime.now()
    callback_record.updated_at = datetime.now()
    
    # Try to intelligently set status based on common field names
    status_value = None
    error_value = None
    
    # Check for common status field names (case-insensitive)
    for key in data.keys():
        key_lower = key.lower()
        if key_lower in ['status', 'state', 'result_status']:
            status_value = str(data[key]).lower() if data[key] else None
        if key_lower in ['error', 'error_message', 'failure', 'error_msg']:
            error_value = str(data[key]) if data[key] else None
    
    # Update status based on received data
    if error_value:
        callback_record.status = CallbackStatus.FAILED
        callback_record.error_message = error_value
    elif status_value:
        # Map common status strings to our enum
        status_mapping = {
            "completed": CallbackStatus.COMPLETED,
            "success": CallbackStatus.COMPLETED,
            "successful": CallbackStatus.COMPLETED,
            "done": CallbackStatus.COMPLETED,
            "finished": CallbackStatus.COMPLETED,
            "failed": CallbackStatus.FAILED,
            "error": CallbackStatus.FAILED,
            "failure": CallbackStatus.FAILED,
            "processing": CallbackStatus.PROCESSING,
            "in_progress": CallbackStatus.PROCESSING,
            "received": CallbackStatus.RECEIVED,
        }
        callback_record.status = status_mapping.get(
            status_value, 
            CallbackStatus.RECEIVED
        )
    else:
        # No status found, mark as received
        callback_record.status = CallbackStatus.RECEIVED
    
    # Mark as completed if status is final
    if callback_record.status in [CallbackStatus.COMPLETED, CallbackStatus.FAILED]:
        callback_record.completed_at = datetime.now()
    
    db.commit()
    db.refresh(callback_record)
    
    return SuccessResponse.create(
        data={
            "callback_id": callback_id,
            "status": str(callback_record.status),
            "received_at": callback_record.received_at.isoformat() if callback_record.received_at else None,
        },
        message="Callback received and processed successfully"
    )


@router.get("/callbacks/{callback_id}", response_model=SuccessResponse[CallbackResponse])
def get_callback(
    callback_id: str,
    db: Session = Depends(get_db),
) -> SuccessResponse[CallbackResponse]:
    """
    Get callback details by callback_id.
    
    Use this to check the status and retrieve results of an async operation.
    """
    callback_record = db.query(CallbackRecords).filter(
        CallbackRecords.callback_id == callback_id
    ).first()
    
    if not callback_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Callback with ID {callback_id} not found"
        )
    
    return SuccessResponse.create(
        data=CallbackResponse.from_orm(callback_record),
        message="Callback retrieved successfully"
    )


@router.get("/callbacks", response_model=PaginatedResponse[CallbackResponse])
def list_callbacks(
    source_api: Optional[str] = Query(None, description="Filter by source API"),
    status: Optional[CallbackStatus] = Query(None, description="Filter by status"),
    workspace_id: Optional[str] = Query(None, description="Filter by workspace ID"),
    correlation_id: Optional[str] = Query(None, description="Filter by correlation ID"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Items per page"),
    db: Session = Depends(get_db),
) -> PaginatedResponse[CallbackResponse]:
    """
    List all callbacks with optional filters.
    
    Use this to:
    - View all callbacks from a specific API
    - Filter by status (pending, completed, failed, etc.)
    - Filter by workspace or correlation ID
    - Poll for completed callbacks
    """
    # Build query
    query = db.query(CallbackRecords)
    
    # Apply filters
    if source_api:
        query = query.filter(CallbackRecords.source_api == source_api)
    if status:
        query = query.filter(CallbackRecords.status == status)
    if workspace_id:
        query = query.filter(CallbackRecords.workspace_id == workspace_id)
    if correlation_id:
        query = query.filter(CallbackRecords.correlation_id == correlation_id)
    
    # Get total count
    total_count = query.count()
    
    # Apply pagination and order
    offset = (page - 1) * page_size
    callbacks = query.order_by(CallbackRecords.created_at.desc()).offset(offset).limit(page_size).all()
    
    # Convert to response models
    callback_responses = [CallbackResponse.from_orm(cb) for cb in callbacks]
    
    return PaginatedResponse.create(
        data=callback_responses,
        total_count=total_count,
        page=page,
        page_size=page_size,
        message=f"Retrieved {len(callback_responses)} callbacks"
    )


@router.put("/callbacks/{callback_id}/status", response_model=SuccessResponse[CallbackResponse])
def update_callback_status(
    callback_id: str,
    data: CallbackStatusUpdate,
    db: Session = Depends(get_db),
) -> SuccessResponse[CallbackResponse]:
    """
    Manually update callback status.
    
    Use this for manual status updates or corrections.
    """
    callback_record = db.query(CallbackRecords).filter(
        CallbackRecords.callback_id == callback_id
    ).first()
    
    if not callback_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Callback with ID {callback_id} not found"
        )
    
    # Update status
    callback_record.status = data.status
    callback_record.updated_at = datetime.now()
    
    # Update response payload if provided
    if data.response_payload is not None:
        callback_record.response_payload = data.response_payload
    
    # Update error message if provided
    if data.error_message is not None:
        callback_record.error_message = data.error_message
    
    # Mark as completed if status is final
    if data.status in [CallbackStatus.COMPLETED, CallbackStatus.FAILED] and not callback_record.completed_at:
        callback_record.completed_at = datetime.now()
    
    db.commit()
    db.refresh(callback_record)
    
    return SuccessResponse.create(
        data=CallbackResponse.from_orm(callback_record),
        message="Callback status updated successfully"
    )


@router.delete("/callbacks/{callback_id}", response_model=SuccessResponse[None])
def delete_callback(
    callback_id: str,
    db: Session = Depends(get_db),
) -> SuccessResponse[None]:
    """
    Delete a callback record.
    
    Use this to clean up old or unnecessary callback records.
    """
    callback_record = db.query(CallbackRecords).filter(
        CallbackRecords.callback_id == callback_id
    ).first()
    
    if not callback_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Callback with ID {callback_id} not found"
        )
    
    db.delete(callback_record)
    db.commit()
    
    return SuccessResponse.create(
        data=None,
        message=f"Callback {callback_id} deleted successfully"
    )

