import time

from fastapi.testclient import TestClient

from backend.app.main import app


def login_payload(identifier="missing@example.test"):
    return {"login_identifier": identifier, "password": "incorrect password"}


def registration_payload(identifier):
    return {"login_identifier": identifier, "password": "long test password"}


def assert_rate_limited(response):
    assert response.status_code == 429
    assert response.json() == {
        "detail": "Too many authentication attempts. Try again later."
    }
    assert int(response.headers["Retry-After"]) > 0


def test_repeated_failed_login_attempts_are_limited_without_account_disclosure(client):
    registered = client.post(
        "/auth/register", json=registration_payload("known@example.test")
    )
    assert registered.status_code == 201

    for _ in range(2):
        known = client.post("/auth/login", json=login_payload("known@example.test"))
        unknown = client.post("/auth/login", json=login_payload("unknown@example.test"))
        assert known.status_code == 401
        assert unknown.status_code == 401

    known_limited = client.post(
        "/auth/login", json=login_payload("known@example.test")
    )
    unknown_limited = client.post(
        "/auth/login", json=login_payload("unknown@example.test")
    )

    assert_rate_limited(known_limited)
    assert_rate_limited(unknown_limited)
    assert known_limited.json() == unknown_limited.json()


def test_login_requests_exceeding_limit_return_retry_after(client):
    for _ in range(2):
        response = client.post("/auth/login", json=login_payload())
        assert response.status_code == 401

    assert_rate_limited(client.post("/auth/login", json=login_payload()))


def test_registration_requests_exceeding_ip_limit(client):
    first = client.post("/auth/register", json=registration_payload("one@example.test"))
    second = client.post("/auth/register", json=registration_payload("two@example.test"))
    limited = client.post("/auth/register", json=registration_payload("three@example.test"))

    assert first.status_code == 201
    assert second.status_code == 201
    assert_rate_limited(limited)


def test_request_succeeds_again_after_rate_limit_window_expires(client):
    for index in range(2):
        response = client.post(
            "/auth/register",
            json=registration_payload(f"expire{index}@example.test"),
        )
        assert response.status_code == 201
    assert_rate_limited(
        client.post("/auth/register", json=registration_payload("blocked@example.test"))
    )

    time.sleep(1.1)
    recovered = client.post(
        "/auth/register", json=registration_payload("recovered@example.test")
    )
    assert recovered.status_code == 201


def test_registration_rate_limits_are_independent_per_client_ip(
    test_db_session_factory, test_rate_limit_store
):
    client_a = TestClient(app, client=("192.0.2.10", 5001))
    client_b = TestClient(app, client=("192.0.2.11", 5002))

    for index in range(2):
        assert client_a.post(
            "/auth/register",
            json=registration_payload(f"a{index}@example.test"),
        ).status_code == 201
    assert_rate_limited(
        client_a.post("/auth/register", json=registration_payload("a3@example.test"))
    )

    independent = client_b.post(
        "/auth/register", json=registration_payload("b@example.test")
    )
    assert independent.status_code == 201
