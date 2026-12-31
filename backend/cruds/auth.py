"""
Database models for authentication system.
"""
import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    TIMESTAMP,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from cruds.db import Base


class AuthProviderType(enum.Enum):
    """Type of authentication provider"""
    GOOGLE = "google"
    EMAIL_OTP = "email_otp"
    
    def __str__(self):
        return self.value
    
    @property
    def value(self):
        return self._value_
    
    def __repr__(self):
        return self.value


class Users(Base):
    """Core user table"""
    __tablename__ = "users"
    
    user_id = Column(String, primary_key=True, index=True)
    email = Column(String, unique=True, nullable=False, index=True)
    email_verified = Column(Boolean, default=False, nullable=False)
    name = Column(String, nullable=True)
    avatar_url = Column(String, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    is_admin = Column(Boolean, default=False, nullable=False, index=True)
    last_login_at = Column(TIMESTAMP, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False)
    meta = Column(JSONB, nullable=False, default={}, server_default="{}")
    
    # Relationships
    auth_providers = relationship("AuthProviders", back_populates="user", cascade="all, delete-orphan")
    sessions = relationship("Sessions", back_populates="user", cascade="all, delete-orphan")


class AuthProviders(Base):
    """Store authentication methods per user"""
    __tablename__ = "auth_providers"
    
    provider_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.user_id"), nullable=False, index=True)
    provider_type = Column(Enum(AuthProviderType), nullable=False, index=True)
    provider_user_id = Column(String, nullable=False)  # e.g., Google sub
    provider_data = Column(JSONB, nullable=False, default={}, server_default="{}")
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    updated_at = Column(TIMESTAMP, default=datetime.now, onupdate=datetime.now, nullable=False)
    
    # Relationships
    user = relationship("Users", back_populates="auth_providers")
    
    __table_args__ = (
        UniqueConstraint('provider_type', 'provider_user_id', name='uq_provider_type_user_id'),
        Index('idx_user_provider', 'user_id', 'provider_type'),
    )


class Sessions(Base):
    """JWT refresh tokens & session management"""
    __tablename__ = "sessions"
    
    session_id = Column(String, primary_key=True, index=True)
    user_id = Column(String, ForeignKey("users.user_id"), nullable=False, index=True)
    refresh_token_hash = Column(String, nullable=False, index=True)
    device_info = Column(JSONB, nullable=False, default={}, server_default="{}")
    ip_address = Column(String, nullable=True)
    user_agent = Column(Text, nullable=True)
    expires_at = Column(TIMESTAMP, nullable=False, index=True)
    last_used_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    
    # Relationships
    user = relationship("Users", back_populates="sessions")
    
    __table_args__ = (
        Index('idx_user_active_sessions', 'user_id', 'is_active', 'expires_at'),
    )


class EmailOTPAttempts(Base):
    """Store OTP attempts for rate limiting and tracking"""
    __tablename__ = "email_otp_attempts"
    
    attempt_id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String, nullable=False, index=True)
    otp_hash = Column(String, nullable=False)
    expires_at = Column(TIMESTAMP, nullable=False, index=True)
    verified = Column(Boolean, default=False, nullable=False)
    verify_attempts_count = Column(Integer, default=0, nullable=False)
    verified_at = Column(TIMESTAMP, nullable=True)
    ip_address = Column(String, nullable=True)
    user_agent = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, default=datetime.now, nullable=False)
    
    __table_args__ = (
        Index('idx_email_verified_expires', 'email', 'verified', 'expires_at'),
    )

