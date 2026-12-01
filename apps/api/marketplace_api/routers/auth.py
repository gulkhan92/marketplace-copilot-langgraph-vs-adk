from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..deps import (
    Principal,
    client_ip,
    current_principal,
    get_db,
    get_settings_dep,
    get_throttle,
    require_csrf_header,
)
from ..errors import problem_responses
from ..rate_limit import limiter, login_limit
from ..schemas import LoginRequest, TokenResponse, UserProfile
from ..security.throttle import LoginThrottle
from ..services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, settings: Settings, token: str, max_age: int) -> None:
    response.set_cookie(
        settings.refresh_cookie_name,
        token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=settings.refresh_cookie_path,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.refresh_cookie_name,
        path=settings.refresh_cookie_path,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Sign in",
    responses=problem_responses(401, 422, 429),
)
@limiter.limit(login_limit)
async def login(
    request: Request,
    body: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    throttle: LoginThrottle = Depends(get_throttle),
) -> TokenResponse:
    """Verifies the credentials and returns a 15 minute access token. The refresh token is set
    as an httpOnly, SameSite=Strict cookie scoped to the auth endpoints."""
    result = await auth_service.login(
        session, settings, throttle, body.email, body.password, client_ip(request)
    )
    _set_refresh_cookie(response, settings, result.refresh_token, result.max_age)
    return TokenResponse(access_token=result.access.token, expires_in=result.access.expires_in)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate the refresh token",
    dependencies=[Depends(require_csrf_header)],
    responses=problem_responses(401, 403),
)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TokenResponse:
    """Exchanges the refresh cookie for a new access token and a new refresh cookie. Presenting
    a token that was already rotated revokes the whole token family."""
    raw = request.cookies.get(settings.refresh_cookie_name)
    try:
        result = await auth_service.refresh(session, settings, raw, client_ip(request))
    except Exception:
        _clear_refresh_cookie(response, settings)
        raise
    _set_refresh_cookie(response, settings, result.refresh_token, result.max_age)
    return TokenResponse(access_token=result.access.token, expires_in=result.access.expires_in)


@router.post(
    "/logout",
    status_code=204,
    summary="Sign out",
    dependencies=[Depends(require_csrf_header)],
    responses=problem_responses(403),
)
async def logout(
    request: Request,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    """Revokes the refresh token family and clears the cookie. Safe to call repeatedly."""
    await auth_service.logout(
        session, settings, request.cookies.get(settings.refresh_cookie_name), client_ip(request)
    )
    response = Response(status_code=204)
    _clear_refresh_cookie(response, settings)
    return response


@router.get(
    "/me", response_model=UserProfile, summary="Current user", responses=problem_responses(401)
)
async def me(principal: Principal = Depends(current_principal)) -> UserProfile:
    return UserProfile(
        user_id=principal.user_id,
        email=principal.email,
        display_name=principal.display_name,
        role=principal.role,
        seller_id=principal.seller_id,
        permissions=sorted(p.value for p in principal.permissions),
    )
