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

from backend.app.main import Base, app, get_db


@pytest.fixture
def client(tmp_path):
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
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
