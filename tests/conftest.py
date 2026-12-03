import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


# Keep application imports during tests away from the development database.
# The fixture itself uses TEST_DATABASE_URL, or a per-test temporary SQLite DB.
development_database_url = os.environ.get("DATABASE_URL")
test_database_url = os.environ.get("TEST_DATABASE_URL")
if test_database_url and test_database_url == development_database_url:
    raise RuntimeError("TEST_DATABASE_URL must be separate from DATABASE_URL")

os.environ["DATABASE_URL"] = test_database_url or "sqlite://"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-never-use-outside-tests"
os.environ.setdefault("ACCESS_TOKEN_EXPIRE_MINUTES", "30")

from backend.app.main import Base, User, app, create_access_token, get_db


@pytest.fixture
def test_db_session_factory(tmp_path):
    configured_test_database_url = os.environ.get("TEST_DATABASE_URL")
    if configured_test_database_url:
        database_url = configured_test_database_url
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
