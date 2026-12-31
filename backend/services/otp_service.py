"""
OTP (One-Time Password) service for email-based authentication
"""
from typing import Optional, Tuple
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
import redis
import settings
from cruds.auth import EmailOTPAttempts
from utils.security import generate_otp, hash_token, verify_password


# Redis client for OTP storage
redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)


async def generate_and_store_otp(
    db: Session,
    email: str,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None
) -> Tuple[str, bool]:
    """
    Generate OTP and store in Redis and database
    
    Args:
        db: Database session
        email: User's email
        ip_address: Request IP address
        user_agent: Request user agent
    
    Returns:
        Tuple of (OTP code, whether rate limit is exceeded)
    """
    email = email.lower()
    
    # Check rate limiting
    if await is_rate_limited(db, email):
        return "", True
    
    # Generate OTP
    otp_code = generate_otp(settings.OTP_LENGTH)
    otp_hash = hash_token(otp_code)
    
    expires_at = datetime.utcnow() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES)
    
    # Store in Redis for fast lookup
    redis_key = f"otp:{email}"
    redis_client.setex(
        redis_key,
        settings.OTP_EXPIRY_MINUTES * 60,
        otp_hash
    )
    
    # Store in database for auditing and rate limiting
    otp_attempt = EmailOTPAttempts(
        email=email,
        otp_hash=otp_hash,
        expires_at=expires_at,
        verified=False,
        verify_attempts_count=0,
        ip_address=ip_address,
        user_agent=user_agent
    )
    
    db.add(otp_attempt)
    db.commit()
    
    return otp_code, False


async def verify_otp(db: Session, email: str, otp_code: str) -> Tuple[bool, Optional[str]]:
    """
    Verify OTP code
    
    Args:
        db: Database session
        email: User's email
        otp_code: OTP code to verify
    
    Returns:
        Tuple of (is_valid, error_message)
    """
    email = email.lower()
    
    # Get from Redis first (faster)
    redis_key = f"otp:{email}"
    stored_otp_hash = redis_client.get(redis_key)
    
    if not stored_otp_hash:
        return False, "OTP expired or not found"
    
    # Get from database to check attempts
    otp_attempt = db.query(EmailOTPAttempts).filter(
        EmailOTPAttempts.email == email,
        EmailOTPAttempts.verified == False,
        EmailOTPAttempts.expires_at > datetime.utcnow()
    ).order_by(EmailOTPAttempts.created_at.desc()).first()
    
    if not otp_attempt:
        return False, "OTP expired or not found"
    
    # Check max attempts
    if otp_attempt.verify_attempts_count >= settings.OTP_MAX_VERIFY_ATTEMPTS:
        # Invalidate OTP
        redis_client.delete(redis_key)
        return False, f"Maximum verification attempts ({settings.OTP_MAX_VERIFY_ATTEMPTS}) exceeded"
    
    # Increment attempt count
    otp_attempt.verify_attempts_count += 1
    db.commit()
    
    # Verify OTP
    otp_hash = hash_token(otp_code)
    
    if otp_hash != stored_otp_hash:
        attempts_left = settings.OTP_MAX_VERIFY_ATTEMPTS - otp_attempt.verify_attempts_count
        return False, f"Invalid OTP. {attempts_left} attempts remaining"
    
    # Mark as verified
    otp_attempt.verified = True
    otp_attempt.verified_at = datetime.utcnow()
    db.commit()
    
    # Delete from Redis
    redis_client.delete(redis_key)
    
    return True, None


async def is_rate_limited(db: Session, email: str) -> bool:
    """
    Check if email has exceeded rate limit for OTP requests
    
    Args:
        db: Database session
        email: User's email
    
    Returns:
        True if rate limited, False otherwise
    """
    email = email.lower()
    cutoff_time = datetime.utcnow() - timedelta(hours=1)
    
    # Count OTP requests in the last hour
    count = db.query(EmailOTPAttempts).filter(
        EmailOTPAttempts.email == email,
        EmailOTPAttempts.created_at > cutoff_time
    ).count()
    
    return count >= settings.OTP_RATE_LIMIT_PER_EMAIL_PER_HOUR


async def cleanup_expired_otps(db: Session) -> int:
    """
    Clean up expired OTP attempts from database
    
    Args:
        db: Database session
    
    Returns:
        Number of records deleted
    """
    # Delete OTPs older than 24 hours
    cutoff_time = datetime.utcnow() - timedelta(hours=24)
    
    count = db.query(EmailOTPAttempts).filter(
        EmailOTPAttempts.created_at < cutoff_time
    ).delete()
    
    db.commit()
    return count


async def get_remaining_attempts(db: Session, email: str) -> Optional[int]:
    """
    Get remaining verification attempts for an OTP
    
    Args:
        db: Database session
        email: User's email
    
    Returns:
        Number of remaining attempts, or None if no active OTP
    """
    email = email.lower()
    
    otp_attempt = db.query(EmailOTPAttempts).filter(
        EmailOTPAttempts.email == email,
        EmailOTPAttempts.verified == False,
        EmailOTPAttempts.expires_at > datetime.utcnow()
    ).order_by(EmailOTPAttempts.created_at.desc()).first()
    
    if not otp_attempt:
        return None
    
    return max(0, settings.OTP_MAX_VERIFY_ATTEMPTS - otp_attempt.verify_attempts_count)

