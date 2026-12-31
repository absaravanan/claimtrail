"""
Security utilities for authentication
"""
import secrets
import hashlib
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from jose import JWTError, jwt
from passlib.context import CryptContext
import pyotp
import settings


# Password hashing context (for OTP and future password auth)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Hash a password using bcrypt"""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash"""
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except Exception:
        return False


def hash_token(token: str) -> str:
    """Hash a token for secure storage (refresh tokens, OTPs)"""
    return hashlib.sha256(token.encode()).hexdigest()


def generate_session_id() -> str:
    """Generate a secure random session ID"""
    return secrets.token_urlsafe(32)


def generate_user_id() -> str:
    """Generate a unique user ID"""
    from datetime import datetime
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    random_part = secrets.token_urlsafe(8)
    return f"user_{timestamp}_{random_part}"


def generate_otp(length: int = 6) -> str:
    """Generate a random numeric OTP"""
    # Generate a random number with specified digits
    min_value = 10 ** (length - 1)
    max_value = (10 ** length) - 1
    return str(secrets.randbelow(max_value - min_value + 1) + min_value)


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """
    Create a JWT access token
    
    Args:
        data: Payload to encode in the token
        expires_delta: Token expiration time
    
    Returns:
        Encoded JWT token
    """
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({
        "exp": expire,
        "iat": datetime.utcnow(),
        "type": "access"
    })
    
    encoded_jwt = jwt.encode(
        to_encode,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt


def create_refresh_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """
    Create a JWT refresh token
    
    Args:
        data: Payload to encode in the token
        expires_delta: Token expiration time
    
    Returns:
        Encoded JWT token
    """
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    
    to_encode.update({
        "exp": expire,
        "iat": datetime.utcnow(),
        "type": "refresh"
    })
    
    encoded_jwt = jwt.encode(
        to_encode,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt


def verify_token(token: str, token_type: str = "access") -> Optional[Dict[str, Any]]:
    """
    Verify and decode a JWT token
    
    Args:
        token: JWT token to verify
        token_type: Expected token type ('access' or 'refresh')
    
    Returns:
        Decoded payload if valid, None otherwise
    """
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM]
        )
        
        # Verify token type
        if payload.get("type") != token_type:
            return None
        
        return payload
    
    except JWTError:
        return None
    except Exception:
        return None


def create_token_pair(user_id: str, email: str, additional_claims: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Create both access and refresh tokens for a user
    
    Args:
        user_id: User's ID
        email: User's email
        additional_claims: Additional claims to include in tokens
    
    Returns:
        Dictionary with access_token, refresh_token, and metadata
    """
    base_payload = {
        "user_id": user_id,
        "email": email,
    }
    
    if additional_claims:
        base_payload.update(additional_claims)
    
    access_token = create_access_token(base_payload)
    refresh_token = create_refresh_token({"user_id": user_id, "email": email})
    
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,  # in seconds
    }


def sanitize_device_info(user_agent: Optional[str] = None, ip_address: Optional[str] = None) -> Dict[str, Any]:
    """
    Sanitize and structure device information
    
    Args:
        user_agent: User agent string
        ip_address: IP address
    
    Returns:
        Sanitized device info dictionary
    """
    return {
        "user_agent": user_agent[:500] if user_agent else None,  # Limit length
        "ip_address": ip_address,
        "timestamp": datetime.utcnow().isoformat(),
    }


def is_token_expired(exp: int) -> bool:
    """Check if a token is expired based on exp claim"""
    return datetime.utcnow().timestamp() > exp

