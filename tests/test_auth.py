from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.main import (
    JWT_ALGORITHM,
    JWT_SECRET_KEY,
    Base,
    User,
    create_access_token,
    get_current_user,
    get_db,
    password_hasher,
)


@pytest.fixture
def auth_probe_client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'auth_probe.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine)
    probe_app = FastAPI()

    @probe_app.get("/protected")
    def protected_route(current_user: User = Depends(get_current_user)):
        return {
            "id": current_user.id,
            "login_identifier": current_user.login_identifier,
        }

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    probe_app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(probe_app), TestingSessionLocal
    finally:
        engine.dispose()


def registration_payload(**overrides):
    payload = {
        "login_identifier": "owner@example.com",
        "password": "correct horse battery staple",
    }
    payload.update(overrides)
    return payload


def test_registration_and_login_succeed_without_disclosing_credentials(client):
    registration = client.post("/auth/register", json=registration_payload())

    assert registration.status_code == 201
    registered_user = registration.json()
    assert registered_user["login_identifier"] == "owner@example.com"
    assert "password" not in registered_user
    assert "password_hash" not in registered_user

    login = client.post("/auth/login", json=registration_payload())

    assert login.status_code == 200
    token_response = login.json()
    assert token_response["token_type"] == "bearer"
    assert token_response["expires_in"] > 0
    assert jwt.decode(
        token_response["access_token"],
        JWT_SECRET_KEY,
        algorithms=[JWT_ALGORITHM],
    )["sub"] == str(registered_user["id"])
    assert "password" not in token_response
    assert "password_hash" not in token_response


def test_registration_rejects_duplicate_login_identifier(client):
    first = client.post("/auth/register", json=registration_payload())
    duplicate = client.post(
        "/auth/register",
        json=registration_payload(password="a different password"),
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Login identifier already registered"}


def test_login_rejects_incorrect_password(client):
    client.post("/auth/register", json=registration_payload())

    response = client.post(
        "/auth/login",
        json=registration_payload(password="incorrect password"),
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect login identifier or password"}


def test_auth_requests_reject_client_supplied_user_id_or_password_hash(client):
    response = client.post(
        "/auth/register",
        json=registration_payload(id=1, password_hash="not-a-hash"),
    )

    assert response.status_code == 422


def test_get_current_user_retrieves_the_token_subject(auth_probe_client):
    probe_client, session_factory = auth_probe_client
    with session_factory() as db:
        user = User(
            login_identifier="probe@example.com",
            password_hash=password_hasher.hash("correct horse battery staple"),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = create_access_token(user.id)
        expected_user = {"id": user.id, "login_identifier": user.login_identifier}

    response = probe_client.get(
        "/protected", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.json() == expected_user


@pytest.mark.parametrize("token_kind", ["malformed", "expired"])
def test_get_current_user_rejects_malformed_or_expired_token(
    auth_probe_client, token_kind
):
    probe_client, _ = auth_probe_client
    if token_kind == "malformed":
        token = "not-a-valid-jwt"
    else:
        token = jwt.encode(
            {
                "sub": "1",
                "exp": datetime.now(timezone.utc) - timedelta(seconds=1),
            },
            JWT_SECRET_KEY,
            algorithm=JWT_ALGORITHM,
        )

    response = probe_client.get(
        "/protected", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


def test_get_current_user_rejects_missing_bearer_token(auth_probe_client):
    probe_client, _ = auth_probe_client

    response = probe_client.get("/protected")

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


def test_get_current_user_rejects_token_signed_by_wrong_key(auth_probe_client):
    probe_client, _ = auth_probe_client
    token = jwt.encode(
        {
            "sub": "1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        "wrong-signing-key-that-is-at-least-32-bytes-long",
        algorithm=JWT_ALGORITHM,
    )

    response = probe_client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


def test_get_current_user_rejects_tampered_signature(auth_probe_client):
    probe_client, _ = auth_probe_client
    token = create_access_token(1)
    header, payload, signature = token.split(".")
    replacement = "A" if signature[0] != "A" else "B"
    tampered_token = ".".join((header, payload, replacement + signature[1:]))

    response = probe_client.get(
        "/protected", headers={"Authorization": f"Bearer {tampered_token}"}
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


@pytest.mark.parametrize(
    "claims",
    [
        {"sub": "1"},
        {"exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
    ],
    ids=["missing-expiration", "missing-subject"],
)
def test_get_current_user_rejects_missing_required_claims(auth_probe_client, claims):
    probe_client, _ = auth_probe_client
    token = jwt.encode(claims, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    response = probe_client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


def test_get_current_user_rejects_invalid_subject(auth_probe_client):
    probe_client, _ = auth_probe_client
    token = jwt.encode(
        {
            "sub": "not-a-user-id",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    response = probe_client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


def test_get_current_user_rejects_token_for_deleted_user(auth_probe_client):
    probe_client, session_factory = auth_probe_client
    with session_factory() as db:
        user = User(
            login_identifier="deleted@example.test",
            password_hash="argon2id$test-hash",
        )
        db.add(user)
        db.commit()
        user_id = user.id
        token = create_access_token(user_id)
        db.delete(user)
        db.commit()

    response = probe_client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


def test_auth_endpoints_reject_oversized_and_malformed_requests(client):
    oversized = client.post(
        "/auth/register",
        json={"login_identifier": "large@example.test", "password": "x" * 10000},
    )
    malformed = client.post(
        "/auth/login",
        content='{"login_identifier":',
        headers={"Content-Type": "application/json"},
    )

    assert oversized.status_code == 422
    assert malformed.status_code == 422
