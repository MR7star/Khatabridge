import secrets

import pytest

from backend.app.main import validate_jwt_secret, validate_rate_limit_storage_url


@pytest.mark.parametrize("secret", [None, "", "too-short"])
def test_jwt_secret_rejects_missing_empty_or_weak_values(secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_jwt_secret(secret)


@pytest.mark.parametrize(
    "secret",
    [
        "replace-with-a-random-secret-of-at-least-32-bytes",
        "YOUR_SECRET_VALUE_CHANGE_ME_12345678901234567890",
        "example-password-placeholder-12345678901234567890",
    ],
)
def test_jwt_secret_rejects_placeholders(secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_jwt_secret(secret)


def test_jwt_secret_accepts_generated_strong_value():
    secret = secrets.token_urlsafe(32)

    assert validate_jwt_secret(secret) == secret


@pytest.mark.parametrize(
    "url",
    [None, "", "memory://", "http://localhost:6379", "redis://", "redis://host:99999"],
)
def test_rate_limit_storage_rejects_missing_or_invalid_urls(url):
    with pytest.raises(RuntimeError, match="RATE_LIMIT_STORAGE_URL"):
        validate_rate_limit_storage_url(url)


def test_rate_limit_storage_requires_shared_redis_even_in_production_config():
    # There is deliberately no in-memory/default production fallback.
    with pytest.raises(RuntimeError, match="RATE_LIMIT_STORAGE_URL"):
        validate_rate_limit_storage_url(None)


@pytest.mark.parametrize(
    "url",
    [
        "redis://localhost:6379/1",
        "rediss://cache.example.net:6380/0",
        "rediss://user:password@cache.example.net:6380/0",
    ],
)
def test_rate_limit_storage_accepts_redis_urls(url):
    assert validate_rate_limit_storage_url(url) == url
