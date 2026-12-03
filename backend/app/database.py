import re
from typing import NamedTuple

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


APPLICATION_DATABASE_NAME = "khatabridge"
POSTGRES_DRIVER = "postgresql+psycopg"


class PostgresDatabaseIdentity(NamedTuple):
    database: str
    server_address: str
    server_port: int


def _parse_url(value: str | None, setting_name: str):
    if not value or not value.strip():
        raise RuntimeError(f"{setting_name} must be set")
    try:
        parsed = make_url(value.strip())
    except Exception:
        raise RuntimeError(f"{setting_name} must be a valid database URL") from None
    return parsed


def validate_application_database_url(value: str | None) -> str:
    parsed = _parse_url(value, "DATABASE_URL")
    if (
        parsed.drivername != POSTGRES_DRIVER
        or not parsed.host
        or parsed.database != APPLICATION_DATABASE_NAME
    ):
        raise RuntimeError(
            "DATABASE_URL must use postgresql+psycopg and target the khatabridge database"
        )
    return value.strip()


def read_postgres_database_identity(database_url: str) -> PostgresDatabaseIdentity:
    """Read server-reported identity; never include the URL in an error."""
    engine = None
    try:
        engine = create_engine(
            database_url,
            poolclass=NullPool,
            connect_args={"connect_timeout": 5},
        )
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT current_database(), inet_server_addr()::text, "
                    "inet_server_port()"
                )
            ).one()
        if not row[0] or not row[1] or not row[2]:
            raise ValueError("incomplete server identity")
        return PostgresDatabaseIdentity(str(row[0]), str(row[1]), int(row[2]))
    except Exception:
        raise RuntimeError(
            "Unable to verify PostgreSQL database identity; refusing destructive test setup"
        ) from None
    finally:
        if engine is not None:
            engine.dispose()


def validate_test_database_url(
    application_url: str | None,
    test_url: str | None,
    identity_reader=read_postgres_database_identity,
) -> str:
    """Validate a configured test URL before fixtures perform destructive setup."""
    parsed_test = _parse_url(test_url, "TEST_DATABASE_URL")

    # SQLite remains available for isolated temporary and configured test databases.
    if parsed_test.drivername.startswith("sqlite"):
        return test_url.strip()

    if (
        parsed_test.drivername != POSTGRES_DRIVER
        or not parsed_test.host
        or not parsed_test.database
    ):
        raise RuntimeError(
            "TEST_DATABASE_URL must use SQLite or postgresql+psycopg"
        )
    if not application_url or not application_url.strip():
        raise RuntimeError(
            "DATABASE_URL is required to verify a PostgreSQL test database"
        )

    validated_application_url = validate_application_database_url(application_url)
    normalized_test_url = test_url.strip()
    if normalized_test_url == validated_application_url:
        raise RuntimeError(
            "TEST_DATABASE_URL must not identify the application database"
        )

    try:
        test_identity = identity_reader(normalized_test_url)
        application_identity = identity_reader(validated_application_url)
    except Exception:
        raise RuntimeError(
            "Unable to verify PostgreSQL database identity; refusing destructive test setup"
        ) from None

    if not isinstance(test_identity, PostgresDatabaseIdentity) or not isinstance(
        application_identity, PostgresDatabaseIdentity
    ):
        raise RuntimeError(
            "Unable to verify PostgreSQL database identity; refusing destructive test setup"
        )
    if not all(test_identity) or not all(application_identity):
        raise RuntimeError(
            "Unable to verify PostgreSQL database identity; refusing destructive test setup"
        )

    if test_identity == application_identity:
        raise RuntimeError(
            "TEST_DATABASE_URL must not identify the application database"
        )

    if not re.search(r"(^|[_-])test($|[_-])", test_identity.database.lower()):
        raise RuntimeError(
            "PostgreSQL TEST_DATABASE_URL must target a clearly dedicated test database"
        )
    return normalized_test_url
