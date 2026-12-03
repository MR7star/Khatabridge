import os
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import validate_test_database_url

# Keep application imports during tests away from the development database.
# The fixture itself uses TEST_DATABASE_URL, or a per-test temporary SQLite DB.
development_database_url = os.environ.get("DATABASE_URL")
test_database_url = os.environ.get("TEST_DATABASE_URL")
# App imports validate their application URL, but API tests always override the
# database dependency with the isolated test engine below. Never point the app's
# module-level engine at a developer or configured test database during import.
os.environ["DATABASE_URL"] = (
    "postgresql+psycopg://test-user@127.0.0.1:5432/khatabridge"
)
os.environ["JWT_SECRET_KEY"] = "test-only-secret-never-use-outside-tests"
os.environ.setdefault("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
os.environ["RATE_LIMIT_STORAGE_URL"] = "redis://localhost:6379/15"
os.environ["LOGIN_LIMIT_PER_IDENTIFIER"] = "2"
os.environ["LOGIN_LIMIT_PER_IP"] = "100"
os.environ["LOGIN_LIMIT_WINDOW_SECONDS"] = "1"
os.environ["REGISTRATION_LIMIT_PER_IP"] = "2"
os.environ["REGISTRATION_LIMIT_WINDOW_SECONDS"] = "1"

from backend.app.main import (
    Base,
    User,
    app,
    create_access_token,
    get_db,
    get_rate_limit_store,
)


class TestRateLimitStore:
    def __init__(self):
        self.counters = {}

    def eval(self, _script, _key_count, key, window_seconds):
        now = time.monotonic()
        count, expires_at = self.counters.get(key, (0, 0))
        if now >= expires_at:
            count, expires_at = 0, now + int(window_seconds)
        count += 1
        self.counters[key] = (count, expires_at)
        ttl = max(1, int(expires_at - now + 0.999))
        return [count, ttl]


@pytest.fixture
def test_rate_limit_store():
    return TestRateLimitStore()


@pytest.fixture
def test_db_session_factory(tmp_path, test_rate_limit_store):
    configured_test_database_url = os.environ.get("TEST_DATABASE_URL")
    if configured_test_database_url:
        database_url = validate_test_database_url(
            development_database_url, configured_test_database_url
        )
    else:
        database_path = tmp_path / "test_businesses.db"
        database_url = f"sqlite:///{database_path}"

    engine_options = (
        {"connect_args": {"check_same_thread": False}}
        if database_url.startswith("sqlite:")
        else {}
    )
    test_engine = create_engine(database_url, **engine_options)
    TestingSessionLocal = sessionmaker(bind=test_engine)
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_rate_limit_store] = lambda: test_rate_limit_store
    try:
        yield TestingSessionLocal
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


@pytest.fixture
def test_user_factory(test_db_session_factory):
    def create_test_user(login_identifier):
        with test_db_session_factory() as db:
            user = User(
                login_identifier=login_identifier,
                password_hash="test-only-placeholder-hash",
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            return user.id, create_access_token(user.id)

    return create_test_user


@pytest.fixture
def client(test_db_session_factory, test_user_factory):
    _, token = test_user_factory("primary-test-user@example.test")
    yield TestClient(app, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def anonymous_client(test_db_session_factory):
    return TestClient(app)


@pytest.fixture
def second_user_client(test_db_session_factory, test_user_factory):
    _, token = test_user_factory("second-test-user@example.test")
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})
