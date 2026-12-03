import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.app.database import (
    PostgresDatabaseIdentity,
    validate_application_database_url,
    validate_test_database_url,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_URL = "postgresql+psycopg://app-user:app-secret@db.internal:5432/khatabridge"
TEST_URL = (
    "postgresql+psycopg://test-user:test-secret@db-test.internal:5432/"
    "khatabridge_test"
)


def test_application_accepts_intended_postgresql_driver_url():
    assert validate_application_database_url(APP_URL) == APP_URL


@pytest.mark.parametrize("url", [None, "", "   "])
def test_application_rejects_missing_database_url(url):
    with pytest.raises(RuntimeError, match="DATABASE_URL must be set"):
        validate_application_database_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///khatabridge.db",
        "mysql+pymysql://user:secret@db.internal/khatabridge",
        "postgresql://user:secret@db.internal/khatabridge",
        "postgresql+psycopg://user:secret@db.internal/other_database",
    ],
)
def test_application_rejects_unsupported_schemes_or_database_names(url):
    with pytest.raises(RuntimeError) as error:
        validate_application_database_url(url)

    assert "secret" not in str(error.value)
    assert url not in str(error.value)


def test_exact_test_url_match_is_rejected_without_connecting():
    def identity_reader(_url):
        pytest.fail("Exact URL matches should be rejected before connecting")

    with pytest.raises(RuntimeError, match="must not identify"):
        validate_test_database_url(APP_URL, APP_URL, identity_reader)


def test_different_urls_for_same_actual_postgres_database_are_rejected():
    app_identity = PostgresDatabaseIdentity("khatabridge", "10.1.2.3", 5432)

    def identity_reader(_url):
        # Different host aliases and credentials reach the same PostgreSQL DB.
        return app_identity

    aliased_test_url = (
        "postgresql+psycopg://other:other-secret@alias.internal:5432/"
        "khatabridge"
    )
    with pytest.raises(RuntimeError, match="must not identify"):
        validate_test_database_url(APP_URL, aliased_test_url, identity_reader)


def test_dedicated_postgres_test_database_is_allowed_after_identity_check():
    identities = {
        APP_URL: PostgresDatabaseIdentity("khatabridge", "10.1.2.3", 5432),
        TEST_URL: PostgresDatabaseIdentity("khatabridge_test", "10.1.2.3", 5432),
    }

    validated = validate_test_database_url(APP_URL, TEST_URL, identities.__getitem__)

    assert validated == TEST_URL


def test_postgres_test_database_without_app_url_fails_safely():
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        validate_test_database_url(None, TEST_URL)


@pytest.mark.parametrize(
    "identity_reader",
    [
        lambda _url: None,
        lambda _url: PostgresDatabaseIdentity("", "", 0),
        lambda _url: (_ for _ in ()).throw(OSError("private connection details")),
    ],
    ids=["no-identity", "incomplete-identity", "connection-failure"],
)
def test_unverifiable_postgres_identity_fails_before_destructive_setup(
    identity_reader,
):
    with pytest.raises(RuntimeError, match="Unable to verify") as error:
        validate_test_database_url(APP_URL, TEST_URL, identity_reader)

    assert "private connection details" not in str(error.value)


def test_temporary_sqlite_test_database_remains_supported(tmp_path):
    sqlite_url = f"sqlite:///{tmp_path / 'isolated-test.db'}"

    assert validate_test_database_url(APP_URL, sqlite_url) == sqlite_url


def test_alembic_offline_upgrade_does_not_require_jwt_or_redis_configuration():
    environment = os.environ.copy()
    environment.pop("JWT_SECRET_KEY", None)
    environment.pop("RATE_LIMIT_STORAGE_URL", None)
    environment["DATABASE_URL"] = APP_URL

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE users" in result.stdout
