from fastapi.testclient import TestClient

from backend.app import main


class HealthyConnection:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, statement):
        assert str(statement) == "SELECT 1"
        return self

    def scalar_one(self):
        return 1


class HealthyEngine:
    def connect(self):
        return HealthyConnection()


def test_liveness_does_not_query_unavailable_dependencies(anonymous_client, monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise AssertionError("Liveness must not check dependencies")

    monkeypatch.setattr(main.engine, "connect", unavailable)
    monkeypatch.setattr(main.rate_limit_redis, "ping", unavailable)

    response = anonymous_client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_returns_ready_when_both_dependencies_work(
    anonymous_client, monkeypatch
):
    monkeypatch.setattr(main, "engine", HealthyEngine())
    monkeypatch.setattr(main.rate_limit_redis, "ping", lambda: True)

    response = anonymous_client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "dependencies": {"postgresql": "available", "redis": "available"},
    }


def test_readiness_returns_503_when_postgresql_fails_without_leaking_details(
    anonymous_client, monkeypatch
):
    def fail_connect():
        raise RuntimeError("postgresql://db-user:private-password@host/db")

    monkeypatch.setattr(main.engine, "connect", fail_connect)
    monkeypatch.setattr(main.rate_limit_redis, "ping", lambda: True)

    response = anonymous_client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "dependencies": {"postgresql": "unavailable", "redis": "available"},
    }
    assert "private-password" not in response.text
    assert "postgresql://" not in response.text


def test_readiness_returns_503_when_redis_fails_without_leaking_details(
    anonymous_client, monkeypatch
):
    monkeypatch.setattr(main, "engine", HealthyEngine())

    def fail_ping():
        raise RuntimeError("redis://redis-user:private-password@host/0")

    monkeypatch.setattr(main.rate_limit_redis, "ping", fail_ping)

    response = anonymous_client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "dependencies": {"postgresql": "available", "redis": "unavailable"},
    }
    assert "private-password" not in response.text
    assert "redis://" not in response.text


def test_readiness_returns_503_when_both_dependencies_fail(anonymous_client, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("private infrastructure details")

    monkeypatch.setattr(main.engine, "connect", fail)
    monkeypatch.setattr(main.rate_limit_redis, "ping", fail)

    response = anonymous_client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "dependencies": {"postgresql": "unavailable", "redis": "unavailable"},
    }
    assert "private infrastructure details" not in response.text


def test_legacy_health_endpoint_keeps_its_existing_response(anonymous_client):
    response = anonymous_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_lifespan_closes_redis_and_disposes_database_engine(monkeypatch):
    calls = []
    monkeypatch.setattr(main.rate_limit_redis, "close", lambda: calls.append("redis"))
    monkeypatch.setattr(main.engine, "dispose", lambda: calls.append("database"))
    monkeypatch.setattr(
        main.rate_limit_redis,
        "ping",
        lambda: (_ for _ in ()).throw(AssertionError("Startup should not probe deps")),
    )

    with TestClient(main.app) as client:
        assert client.get("/health/live").status_code == 200

    assert calls == ["redis", "database"]
