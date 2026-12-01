"""Roles and the permission matrix. The same matrix is documented in docs/SECURITY.md."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"
    SELLER = "seller"
    VIEWER = "viewer"


class Permission(StrEnum):
    ANALYTICS_READ = "analytics:read"
    REVIEWS_SEARCH = "reviews:search"
    COPILOT_USE = "copilot:use"
    LAB_USE = "lab:use"
    DATA_EXPORT = "data:export"
    USERS_MANAGE = "users:manage"
    AUDIT_READ = "audit:read"


MATRIX: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.ANALYST: frozenset(
        {
            Permission.ANALYTICS_READ,
            Permission.REVIEWS_SEARCH,
            Permission.COPILOT_USE,
            Permission.LAB_USE,
            Permission.DATA_EXPORT,
        }
    ),
    # Seller permissions apply to the own seller scope only, enforced by Row Level Security.
    Role.SELLER: frozenset(
        {
            Permission.ANALYTICS_READ,
            Permission.REVIEWS_SEARCH,
            Permission.COPILOT_USE,
            Permission.DATA_EXPORT,
        }
    ),
    Role.VIEWER: frozenset({Permission.ANALYTICS_READ}),
}


def permissions_for(role: str) -> frozenset[Permission]:
    try:
        return MATRIX[Role(role)]
    except ValueError:
        return frozenset()
