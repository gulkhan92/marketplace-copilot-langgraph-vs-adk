"""Unit tests that need no database."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from marketplace_api.security.passwords import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    validate_password,
    verify_password,
)
from marketplace_api.security.permissions import MATRIX, Permission, Role, permissions_for
from marketplace_api.security.throttle import LoginThrottle
from marketplace_api.security.tokens import (
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    keyed_hash,
    new_refresh_token,
)

from .conftest import make_settings


def test_password_hash_is_argon2id_and_verifies() -> None:
    hashed = hash_password("a-sufficiently-long-password")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "a-sufficiently-long-password")
    assert not verify_password(hashed, "a-different-long-password")


def test_password_policy_minimum_length() -> None:
    with pytest.raises(ValueError):
        validate_password("x" * (MIN_PASSWORD_LENGTH - 1))
    validate_password("x" * MIN_PASSWORD_LENGTH)


def test_unknown_account_is_verified_against_a_dummy_hash() -> None:
    assert verify_password(None, "anything-at-all-123") is False
    assert verify_password("not-a-hash", "anything-at-all-123") is False


def test_access_token_roundtrip_and_claims() -> None:
    settings = make_settings()
    uid = uuid.uuid4()
    token = create_access_token(settings, uid, "seller", "s001")
    claims = decode_access_token(settings, token.token)
    assert (
        claims["sub"] == str(uid) and claims["role"] == "seller" and claims["seller_id"] == "s001"
    )
    assert token.expires_in == 900
    assert claims["exp"] - claims["iat"] == 900


def test_access_token_rejections() -> None:
    settings = make_settings()
    uid = uuid.uuid4()
    expired = create_access_token(
        settings, uid, "admin", None, datetime.now(UTC) - timedelta(hours=1)
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(settings, expired.token)
    other = make_settings(jwt_secret="another-secret-another-secret-0123456789")
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(settings, create_access_token(other, uid, "admin", None).token)
    unsigned = jwt.encode({"sub": str(uid)}, key="", algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(settings, unsigned)
    wrong_audience = make_settings(jwt_audience="someone-else")
    with pytest.raises(jwt.InvalidAudienceError):
        decode_access_token(settings, create_access_token(wrong_audience, uid, "admin", None).token)


def test_refresh_tokens_are_random_and_stored_as_digests() -> None:
    a, b = new_refresh_token(), new_refresh_token()
    assert a != b and len(a) >= 64
    assert hash_refresh_token(a) != a and len(hash_refresh_token(a)) == 64


def test_keyed_hash_is_stable_and_keyed() -> None:
    s1, s2 = make_settings(), make_settings(audit_hash_key="x" * 40)
    assert keyed_hash(s1, "ip", "203.0.113.7") == keyed_hash(s1, "ip", "203.0.113.7")
    assert keyed_hash(s1, "ip", "203.0.113.7") != keyed_hash(s2, "ip", "203.0.113.7")
    assert keyed_hash(s1, "ip", "203.0.113.7") != keyed_hash(s1, "email", "203.0.113.7")


def test_permission_matrix_invariants() -> None:
    assert MATRIX[Role.ADMIN] == frozenset(Permission)
    for role in (Role.ANALYST, Role.SELLER, Role.VIEWER):
        assert Permission.USERS_MANAGE not in MATRIX[role]
        assert Permission.AUDIT_READ not in MATRIX[role]
    assert Permission.COPILOT_USE not in MATRIX[Role.VIEWER]
    assert Permission.LAB_USE not in MATRIX[Role.SELLER]
    assert permissions_for("unknown") == frozenset()


def test_throttle_progressive_backoff() -> None:
    now = [0.0]
    throttle = LoginThrottle(free_attempts=3, base_seconds=2, max_seconds=30, clock=lambda: now[0])
    key = "a@example.com|203.0.113.7"
    for _ in range(2):
        throttle.record_failure(key)
        assert throttle.retry_after(key) == 0
    throttle.record_failure(key)  # third failure: 2 seconds
    assert throttle.retry_after(key) == 2
    now[0] += 2
    assert throttle.retry_after(key) == 0
    throttle.record_failure(key)  # fourth failure: 4 seconds
    assert throttle.retry_after(key) == 4
    for _ in range(10):
        throttle.record_failure(key)
    assert throttle.retry_after(key) == 30  # capped
    throttle.record_success(key)
    assert throttle.retry_after(key) == 0


def test_throttle_is_bounded() -> None:
    throttle = LoginThrottle(max_entries=10)
    for i in range(100):
        throttle.record_failure(f"k{i}")
    assert len(throttle._entries) <= 10


def test_settings_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        make_settings(cors_origins=["*"])
    with pytest.raises(ValueError):
        make_settings(jwt_secret="short")
    with pytest.raises(ValueError):
        make_settings(audit_hash_key="short")
    with pytest.raises(ValueError):
        make_settings(app_env="production", cookie_secure=False)
    assert make_settings(cors_origins="http://a.test, http://b.test").cors_origins == [
        "http://a.test",
        "http://b.test",
    ]
