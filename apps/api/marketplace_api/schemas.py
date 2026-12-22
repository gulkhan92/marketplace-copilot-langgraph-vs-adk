"""Request and response models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from .security.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH

Email = Annotated[str, StringConstraints(max_length=254, strip_whitespace=True)]


class LoginRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"email": "analyst@example.com", "password": "a-long-demo-password"}]
        }
    )
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=MAX_PASSWORD_LENGTH)]


class TokenResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"access_token": "eyJhbGciOi...", "token_type": "bearer", "expires_in": 900}
            ]
        }
    )
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int = Field(description="Lifetime of the access token in seconds")


class UserProfile(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "user_id": "0b5f1f0e-7e0a-4d57-9d4c-1c7f2b7a6a10",
                    "email": "analyst@example.com",
                    "display_name": "Demo Analyst",
                    "role": "analyst",
                    "seller_id": None,
                    "permissions": ["analytics:read", "copilot:use"],
                }
            ]
        }
    )
    user_id: uuid.UUID
    email: str
    display_name: str
    role: str
    seller_id: str | None = None
    permissions: list[str]


class DataScope(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "role": "seller",
                    "seller_id": "4a3ca9315b744ce9f8e9374361493884",
                    "order_items": 1850,
                    "orders": 1700,
                    "sellers": 1,
                    "review_chunks": 640,
                }
            ]
        }
    )
    """Number of rows visible to the caller. Demonstrates Row Level Security."""

    role: str
    seller_id: str | None
    order_items: int
    orders: int
    sellers: int
    review_chunks: int


class AdminUser(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "user_id": "0b5f1f0e-7e0a-4d57-9d4c-1c7f2b7a6a10",
                    "email": "analyst@example.com",
                    "display_name": "Demo Analyst",
                    "role": "analyst",
                    "seller_id": None,
                    "is_active": True,
                    "created_at": "2026-12-01T10:00:00Z",
                }
            ]
        }
    )
    user_id: uuid.UUID
    email: str
    display_name: str
    role: str
    seller_id: str | None
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "email": "new.analyst@example.com",
                    "display_name": "New Analyst",
                    "role": "analyst",
                    "password": "a-long-demo-password",
                }
            ]
        }
    )
    email: EmailStr
    display_name: Annotated[
        str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)
    ]
    role: str
    seller_id: str | None = None
    password: Annotated[
        str, StringConstraints(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    ]


class UserUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"role": "analyst", "is_active": True}]}
    )
    role: str | None = None
    seller_id: str | None = None
    is_active: bool | None = None
    display_name: (
        Annotated[str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)]
        | None
    ) = None


class AuditEntry(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "audit_id": 42,
                    "ts": "2026-12-01T10:00:00Z",
                    "actor_id": "0b5f1f0e-7e0a-4d57-9d4c-1c7f2b7a6a10",
                    "action": "login",
                    "resource": None,
                    "detail": {},
                }
            ]
        }
    )
    audit_id: int
    ts: datetime
    actor_id: uuid.UUID | None
    actor_email: str | None = None
    action: str
    resource: str | None
    detail: dict[str, Any]


class HealthStatus(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "ok",
                    "version": "0.3.0",
                    "checks": {"database": "ok", "schema": "migrated"},
                }
            ]
        }
    )
    status: str = Field(examples=["ok"])
    version: str
    checks: dict[str, str] = Field(default_factory=dict)
