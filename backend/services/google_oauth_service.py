"""
Google OAuth service for SSO authentication
"""
import logging
from typing import Optional, Dict, Any
from google_auth_oauthlib.flow import Flow
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
import settings

logger = logging.getLogger(__name__)


def get_google_oauth_flow() -> Optional[Flow]:
    """
    Create Google OAuth flow
    
    Returns:
        Flow object if configured, None otherwise
    """
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        logger.warning("Google OAuth not configured (missing client ID or secret)")
        return None
    
    logger.info(f"Creating Google OAuth flow with redirect_uri: {settings.GOOGLE_REDIRECT_URI}")
    
    try:
        # Create OAuth flow
        flow = Flow.from_client_config(
            client_config={
                "web": {
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
                }
            },
            scopes=[
                "openid",
                "https://www.googleapis.com/auth/userinfo.email",
                "https://www.googleapis.com/auth/userinfo.profile",
            ],
        )
        
        flow.redirect_uri = settings.GOOGLE_REDIRECT_URI
        
        return flow
    
    except Exception as e:
        logger.error(f"Failed to create Google OAuth flow: {str(e)}")
        return None


def get_google_auth_url(state: Optional[str] = None) -> Optional[str]:
    """
    Get Google OAuth authorization URL
    
    Args:
        state: Optional state parameter for CSRF protection
    
    Returns:
        Authorization URL if configured, None otherwise
    """
    flow = get_google_oauth_flow()
    
    if not flow:
        return None
    
    try:
        auth_url, _ = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            state=state,
            prompt="select_account"  # Force account selection
        )
        
        return auth_url
    
    except Exception as e:
        logger.error(f"Failed to generate Google auth URL: {str(e)}")
        return None


async def exchange_code_for_tokens(code: str) -> Optional[Dict[str, Any]]:
    """
    Exchange authorization code for tokens
    
    Args:
        code: Authorization code from Google
    
    Returns:
        Token data if successful, None otherwise
    """
    flow = get_google_oauth_flow()
    
    if not flow:
        return None
    
    try:
        # Exchange code for tokens
        flow.fetch_token(code=code)
        
        credentials = flow.credentials
        
        return {
            "access_token": credentials.token,
            "refresh_token": credentials.refresh_token,
            "id_token": credentials.id_token,
            "token_uri": credentials.token_uri,
            "scopes": credentials.scopes,
        }
    
    except Exception as e:
        logger.error(f"Failed to exchange code for tokens: {str(e)}")
        return None


async def get_user_info_from_token(id_token_str: str) -> Optional[Dict[str, Any]]:
    """
    Get user information from ID token
    
    Args:
        id_token_str: ID token from Google
    
    Returns:
        User information if valid, None otherwise
    """
    try:
        # Verify and decode ID token
        idinfo = id_token.verify_oauth2_token(
            id_token_str,
            google_requests.Request(),
            settings.GOOGLE_CLIENT_ID
        )
        
        # Verify issuer
        if idinfo["iss"] not in ["accounts.google.com", "https://accounts.google.com"]:
            logger.error("Invalid token issuer")
            return None
        
        return {
            "google_id": idinfo.get("sub"),
            "email": idinfo.get("email"),
            "email_verified": idinfo.get("email_verified", False),
            "name": idinfo.get("name"),
            "given_name": idinfo.get("given_name"),
            "family_name": idinfo.get("family_name"),
            "picture": idinfo.get("picture"),
            "locale": idinfo.get("locale"),
        }
    
    except ValueError as e:
        logger.error(f"Invalid ID token: {str(e)}")
        return None
    except Exception as e:
        logger.error(f"Failed to get user info from token: {str(e)}")
        return None


async def handle_google_callback(code: str) -> Optional[Dict[str, Any]]:
    """
    Handle Google OAuth callback
    
    Args:
        code: Authorization code from Google
    
    Returns:
        User information if successful, None otherwise
    """
    # Exchange code for tokens
    token_data = await exchange_code_for_tokens(code)
    
    if not token_data or not token_data.get("id_token"):
        return None
    
    # Get user info from ID token
    user_info = await get_user_info_from_token(token_data["id_token"])
    
    if not user_info:
        return None
    
    # Add token data to user info
    user_info["google_access_token"] = token_data.get("access_token")
    user_info["google_refresh_token"] = token_data.get("refresh_token")
    
    return user_info

