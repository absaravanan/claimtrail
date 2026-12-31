"""
Authentication API endpoints
"""
import logging
from typing import Optional
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from sqlalchemy.orm import Session
import settings
from cruds.db import get_db
from cruds.auth import Users, AuthProviderType
from endpoints.schemas import (
    SendOTPRequest, VerifyOTPRequest, RefreshTokenRequest,
    OTPResponse, TokenResponse, UserResponse, GoogleAuthURLResponse,
    SessionListResponse, LogoutResponse, AuthConfigResponse,
    UpdateProfileRequest, UpdateProfileResponse,
)
from services import auth_service, otp_service, email_service, google_oauth_service
from utils.dependencies import (
    get_current_user, get_current_user_optional,
    get_client_ip, get_user_agent, is_effective_admin,
)
from utils.security import create_token_pair, verify_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth")


def _build_unified_context_payload(current_user: Users) -> dict:
    workspace_id = str(current_user.user_id)
    workspace_name = current_user.name or current_user.email
    return {
        "_id": workspace_id,
        "email": current_user.email,
        "name": current_user.name,
        "imageUrl": current_user.avatar_url,
        "lastActiveWorkspaceId": workspace_id,
        "workspaces": [
            {
                "_id": workspace_id,
                "name": workspace_name,
                "status": "active",
                "role": "admin" if is_effective_admin(current_user) else "member",
            }
        ],
    }


# ============================================================
# Public Endpoints (work regardless of AUTH_ENABLED setting)
# ============================================================

@router.get("/config", response_model=AuthConfigResponse)
async def get_auth_config():
    """
    Get authentication configuration.
    
    Frontend calls this to check if auth is enabled and what providers are available.
    This endpoint is public and always accessible.
    """
    return AuthConfigResponse(
        auth_enabled=settings.AUTH_ENABLED,
        providers={
            "google_sso": settings.AUTH_ENABLED and bool(settings.GOOGLE_CLIENT_ID),
            "email_otp": settings.AUTH_ENABLED and bool(settings.SMTP_USER),
        },
        default_user={
            "user_id": settings.DEFAULT_USER_ID,
            "email": settings.DEFAULT_USER_EMAIL,
            "name": settings.DEFAULT_USER_NAME,
        } if not settings.AUTH_ENABLED else None
    )


# ============================================================
# Email OTP Authentication (only when AUTH_ENABLED=true)
# ============================================================

if settings.AUTH_ENABLED:
    
    @router.post("/otp/send", response_model=OTPResponse)
    async def send_otp(
        request: Request,
        otp_request: SendOTPRequest,
        db: Session = Depends(get_db)
    ):
        """
        Send OTP to email address.
        
        Rate limited to prevent abuse.
        """
        try:
            # Refuse throwaway inboxes: each new email mints a fresh token
            # credit, so disposable domains are the cheapest way to farm it.
            if auth_service.is_disposable_email(otp_request.email):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Disposable email addresses are not allowed. Please use a permanent email.",
                )

            # Get client info for rate limiting
            ip_address = get_client_ip(request)
            user_agent = get_user_agent(request)

            # Generate and store OTP
            otp_code, rate_limited = await otp_service.generate_and_store_otp(
                db, otp_request.email, ip_address, user_agent
            )
            
            if rate_limited:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many OTP requests. Please try again later."
                )
            
            # Send OTP via email
            email_sent = await email_service.send_otp_email(
                otp_request.email,
                otp_code,
                settings.OTP_EXPIRY_MINUTES
            )
            
            if not email_sent:
                logger.warning(f"Failed to send OTP email to {otp_request.email}")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Failed to send OTP email. Please verify SMTP settings and try again."
                )
            
            return OTPResponse(
                success=True,
                message="OTP sent to your email address",
                expires_in_minutes=settings.OTP_EXPIRY_MINUTES
            )
        
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error sending OTP: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to send OTP"
            )
    
    
    @router.post("/otp/verify", response_model=TokenResponse)
    async def verify_otp(
        request: Request,
        verify_request: VerifyOTPRequest,
        db: Session = Depends(get_db)
    ):
        """
        Verify OTP and authenticate user.
        
        Creates user if doesn't exist (sign up flow).
        """
        try:
            # Verify OTP
            is_valid, error_message = await otp_service.verify_otp(
                db, verify_request.email, verify_request.otp
            )
            
            if not is_valid:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=error_message or "Invalid OTP"
                )
            
            # Get or create user
            user = await auth_service.get_user_by_email(db, verify_request.email)
            
            is_new_user = False
            if not user:
                # Create new user
                user = await auth_service.create_user(
                    db,
                    email=verify_request.email,
                    email_verified=True,  # Email verified through OTP
                    meta={"signup_method": "email_otp"}
                )
                is_new_user = True
                
                # Add email OTP auth provider
                await auth_service.add_auth_provider(
                    db,
                    user_id=user.user_id,
                    provider_type=AuthProviderType.EMAIL_OTP,
                    provider_user_id=verify_request.email,
                    provider_data={"verified_at": str(user.created_at)}
                )
            else:
                # Mark email as verified
                if not user.email_verified:
                    user.email_verified = True
                    db.commit()
            
            # Update last login
            await auth_service.update_last_login(db, user.user_id)
            
            # Create tokens
            token_data = create_token_pair(user.user_id, user.email)
            
            # Create session
            ip_address = get_client_ip(request)
            user_agent = get_user_agent(request)
            
            await auth_service.create_session(
                db,
                user_id=user.user_id,
                refresh_token=token_data["refresh_token"],
                ip_address=ip_address,
                user_agent=user_agent,
                device_info={"login_method": "email_otp"}
            )
            
            # Send welcome email for new users
            if is_new_user:
                await email_service.send_welcome_email(user.email, user.name)
            
            # Build user response
            user_response = UserResponse(
                user_id=user.user_id,
                email=user.email,
                name=user.name,
                avatar_url=user.avatar_url,
                email_verified=user.email_verified,
                is_active=user.is_active,
                is_admin=user.is_admin,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
            )
            
            return TokenResponse(
                access_token=token_data["access_token"],
                refresh_token=token_data["refresh_token"],
                token_type=token_data["token_type"],
                expires_in=token_data["expires_in"],
                user=user_response
            )
        
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error verifying OTP: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication failed"
            )
    
    
    @router.post("/otp/resend", response_model=OTPResponse)
    async def resend_otp(
        request: Request,
        otp_request: SendOTPRequest,
        db: Session = Depends(get_db)
    ):
        """Resend OTP (same as send endpoint)"""
        return await send_otp(request, otp_request, db)


# ============================================================
# Google OAuth Authentication (only when AUTH_ENABLED=true)
# ============================================================

if settings.AUTH_ENABLED and settings.GOOGLE_CLIENT_ID:
    
    @router.get("/google/login", response_model=GoogleAuthURLResponse)
    async def google_login():
        """
        Initiate Google OAuth flow.
        
        Returns authorization URL to redirect user to.
        """
        try:
            auth_url = google_oauth_service.get_google_auth_url()
            
            if not auth_url:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Google OAuth not configured"
                )
            
            return GoogleAuthURLResponse(auth_url=auth_url)
        
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error generating Google auth URL: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to initiate Google login"
            )
    
    
    @router.get("/google/callback")
    async def google_callback(
        request: Request,
        code: str,
        state: Optional[str] = None,
        db: Session = Depends(get_db)
    ):
        """
        Handle Google OAuth callback.
        
        Exchanges code for user information and authenticates user.
        """
        try:
            # Handle Google callback
            user_info = await google_oauth_service.handle_google_callback(code)
            
            if not user_info:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Failed to authenticate with Google"
                )
            
            google_id = user_info.get("google_id")
            email = user_info.get("email")
            
            if not google_id or not email:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid user information from Google"
                )

            if auth_service.is_disposable_email(email):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Disposable email addresses are not allowed.",
                )

            # Get or create user
            user = await auth_service.get_user_by_provider(
                db, AuthProviderType.GOOGLE, google_id
            )
            
            is_new_user = False
            if not user:
                # Check if user exists with same email
                user = await auth_service.get_user_by_email(db, email)
                
                if not user:
                    # Create new user
                    user = await auth_service.create_user(
                        db,
                        email=email,
                        name=user_info.get("name"),
                        avatar_url=user_info.get("picture"),
                        email_verified=user_info.get("email_verified", False),
                        meta={"signup_method": "google"}
                    )
                    is_new_user = True
                
                # Add Google auth provider
                await auth_service.add_auth_provider(
                    db,
                    user_id=user.user_id,
                    provider_type=AuthProviderType.GOOGLE,
                    provider_user_id=google_id,
                    provider_data={
                        "email": email,
                        "name": user_info.get("name"),
                        "picture": user_info.get("picture"),
                    }
                )
            
            # Update last login
            await auth_service.update_last_login(db, user.user_id)
            
            # Create tokens
            token_data = create_token_pair(user.user_id, user.email)
            
            # Create session
            ip_address = get_client_ip(request)
            user_agent = get_user_agent(request)
            
            await auth_service.create_session(
                db,
                user_id=user.user_id,
                refresh_token=token_data["refresh_token"],
                ip_address=ip_address,
                user_agent=user_agent,
                device_info={"login_method": "google"}
            )
            
            # Send welcome email for new users
            if is_new_user:
                await email_service.send_welcome_email(user.email, user.name)
            
            # Redirect to frontend with tokens
            frontend_url = settings.FRONTEND_URL
            redirect_query = urlencode({
                "access_token": token_data["access_token"],
                "refresh_token": token_data["refresh_token"],
            })
            redirect_url = f"{frontend_url}/#/auth/callback?{redirect_query}"
            
            from fastapi.responses import RedirectResponse
            return RedirectResponse(url=redirect_url)
        
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error handling Google callback: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication failed"
            )


# ============================================================
# Token Management (only when AUTH_ENABLED=true)
# ============================================================

if settings.AUTH_ENABLED:
    
    @router.post("/refresh", response_model=TokenResponse)
    async def refresh_token(
        refresh_request: RefreshTokenRequest,
        db: Session = Depends(get_db)
    ):
        """
        Refresh access token using refresh token.
        """
        try:
            # Verify refresh token
            payload = verify_token(refresh_request.refresh_token, token_type="refresh")
            
            if not payload:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid refresh token"
                )
            
            # Verify session
            session = await auth_service.verify_session(db, refresh_request.refresh_token)
            
            if not session:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session expired or invalid"
                )
            
            # Get user
            user = await auth_service.get_user_by_id(db, session.user_id)
            
            if not user or not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User not found or inactive"
                )
            
            # Create new access token (keep same refresh token)
            token_data = create_token_pair(user.user_id, user.email)
            
            # Build user response
            user_response = UserResponse(
                user_id=user.user_id,
                email=user.email,
                name=user.name,
                avatar_url=user.avatar_url,
                email_verified=user.email_verified,
                is_active=user.is_active,
                is_admin=user.is_admin,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
            )
            
            return TokenResponse(
                access_token=token_data["access_token"],
                refresh_token=refresh_request.refresh_token,  # Return original refresh token
                token_type=token_data["token_type"],
                expires_in=token_data["expires_in"],
                user=user_response
            )
        
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error refreshing token: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to refresh token"
            )


# ============================================================
# User Information & Session Management
# ============================================================

@router.get("/me", response_model=UserResponse)
async def get_current_user_info(
    current_user: Users = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get current user information"""
    return UserResponse(
        user_id=current_user.user_id,
        email=current_user.email,
        name=current_user.name,
        avatar_url=current_user.avatar_url,
        email_verified=current_user.email_verified,
        is_active=current_user.is_active,
        is_admin=is_effective_admin(current_user),
        last_login_at=current_user.last_login_at,
        created_at=current_user.created_at,
    )


@router.get("/me/unified-context")
async def get_current_user_unified_context(
    current_user: Users = Depends(get_current_user),
):
    """Return the legacy widget profile shape backed by native local auth."""
    return {"data": _build_unified_context_payload(current_user)}


if settings.AUTH_ENABLED:
    
    @router.patch("/me", response_model=UpdateProfileResponse)
    async def update_profile(
        update_request: UpdateProfileRequest,
        current_user: Users = Depends(get_current_user),
        db: Session = Depends(get_db)
    ):
        """Update user profile"""
        try:
            if update_request.name is not None:
                current_user.name = update_request.name
            
            if update_request.avatar_url is not None:
                current_user.avatar_url = update_request.avatar_url
            
            db.commit()
            db.refresh(current_user)
            
            user_response = UserResponse(
                user_id=current_user.user_id,
                email=current_user.email,
                name=current_user.name,
                avatar_url=current_user.avatar_url,
                email_verified=current_user.email_verified,
                is_active=current_user.is_active,
                is_admin=current_user.is_admin,
                last_login_at=current_user.last_login_at,
                created_at=current_user.created_at,
            )
            
            return UpdateProfileResponse(
                success=True,
                message="Profile updated successfully",
                user=user_response
            )
        
        except Exception as e:
            logger.error(f"Error updating profile: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update profile"
            )
    
    
    @router.post("/logout", response_model=LogoutResponse)
    async def logout(
        request: Request,
        current_user: Users = Depends(get_current_user),
        refresh_token: Optional[str] = None,
        db: Session = Depends(get_db)
    ):
        """Logout current session"""
        try:
            if refresh_token:
                session = await auth_service.verify_session(db, refresh_token)
                if session:
                    await auth_service.invalidate_session(db, session.session_id)
                    return LogoutResponse(
                        success=True,
                        message="Logged out successfully",
                        sessions_invalidated=1
                    )
            
            return LogoutResponse(
                success=True,
                message="Logged out",
                sessions_invalidated=0
            )
        
        except Exception as e:
            logger.error(f"Error during logout: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Logout failed"
            )
    
    
    @router.post("/logout-all", response_model=LogoutResponse)
    async def logout_all_devices(
        current_user: Users = Depends(get_current_user),
        db: Session = Depends(get_db)
    ):
        """Logout from all devices"""
        try:
            count = await auth_service.invalidate_all_user_sessions(db, current_user.user_id)
            
            return LogoutResponse(
                success=True,
                message=f"Logged out from all devices",
                sessions_invalidated=count
            )
        
        except Exception as e:
            logger.error(f"Error during logout-all: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Logout failed"
            )

