from fastapi.testclient import TestClient

from backend.app.main import app


client = TestClient(app)


def test_root_returns_welcome_message():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": "Welcome to KhataBridge"}


def test_health_returns_healthy_status():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_business_profile_accepts_valid_data():
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "Sam Lee",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 200
    assert response.json() == {
        "message": "Business profile received",
        "business": profile,
    }


def test_business_profile_rejects_missing_required_field():
    profile = {
        "business_name": "Corner Shop",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_name" for error in response.json()["detail"])


def test_business_profile_rejects_empty_string():
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_name" for error in response.json()["detail"])


def test_business_profile_rejects_whitespace_only_string():
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "   ",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_name" for error in response.json()["detail"])


def test_business_profile_rejects_negative_monthly_revenue():
    profile = {
        "business_name": "Corner Shop",
        "owner_name": "Sam Lee",
        "business_type": "Retail",
        "monthly_revenue": -1,
    }

    response = client.post("/businesses", json=profile)

    assert response.status_code == 422
    assert any(error["loc"][-1] == "monthly_revenue" for error in response.json()["detail"])
