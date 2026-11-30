import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.main import Base, app, get_db


@pytest.fixture
def client(tmp_path):
    database_path = tmp_path / "test_businesses.db"
    test_engine = create_engine(
        f"sqlite:///{database_path}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(bind=test_engine)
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


def test_root_returns_welcome_message(client):
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": "Welcome to KhataBridge"}


def test_health_returns_healthy_status(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_business_profile_accepts_valid_data(client):
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "Sam Lee",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Business profile received"
    assert body["business"] == {"id": 1, **profile}

    retrieved = client.get(f"/businesses/{body['business']['id']}")
    assert retrieved.status_code == 200
    assert retrieved.json() == {"business": body["business"]}


def test_get_business_returns_404_for_unknown_id(client):
    response = client.get("/businesses/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Business not found"}


def test_business_profile_rejects_missing_required_field(client):
    profile = {
        "business_name": "Corner Shop",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_name" for error in response.json()["detail"])


def test_business_profile_rejects_empty_string(client):
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_name" for error in response.json()["detail"])


def test_business_profile_rejects_whitespace_only_string(client):
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "   ",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_name" for error in response.json()["detail"])


def test_business_profile_rejects_negative_monthly_revenue(client):
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "Sam Lee",
        "business_type": "Retail",
        "monthly_revenue": -1,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "monthly_revenue" for error in response.json()["detail"])
