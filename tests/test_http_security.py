import asyncio

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.app.http_security import (
    RequestBodyLimitMiddleware,
    SecurityHeadersMiddleware,
    configure_cors,
    parse_cors_configuration,
    validate_max_request_body_bytes,
)


def make_probe_app(body_limit=8, origins=None, credentials=False):
    probe = FastAPI()
    probe.add_middleware(RequestBodyLimitMiddleware, max_bytes=body_limit)
    if origins is not None:
        configure_cors(probe, origins, credentials)
    probe.add_middleware(SecurityHeadersMiddleware)

    @probe.post("/echo")
    async def echo(request: Request):
        return {"body_size": len(await request.body())}

    @probe.get("/echo")
    async def echo_get():
        return {"ok": True}

    return probe


def test_default_and_configured_body_size_limits():
    assert validate_max_request_body_bytes(None) == 1_048_576
    assert validate_max_request_body_bytes("2048") == 2048


@pytest.mark.parametrize("value", ["", "abc", "0", "-1", "1.5"])
def test_invalid_body_size_configuration_is_rejected(value):
    with pytest.raises(RuntimeError, match="MAX_REQUEST_BODY_BYTES"):
        validate_max_request_body_bytes(value)


def test_normal_request_below_body_limit_is_accepted():
    with TestClient(make_probe_app(body_limit=8)) as client:
        response = client.post("/echo", content=b"1234567")

    assert response.status_code == 200
    assert response.json() == {"body_size": 7}


def test_request_exactly_at_body_limit_is_accepted():
    with TestClient(make_probe_app(body_limit=8)) as client:
        response = client.post("/echo", content=b"12345678")

    assert response.status_code == 200
    assert response.json() == {"body_size": 8}


def test_oversized_content_length_is_rejected_before_body_parsing():
    with TestClient(make_probe_app(body_limit=8)) as client:
        response = client.post(
            "/echo",
            content=b"12345678",
            headers={"Content-Length": "9"},
        )

    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}


def test_oversized_stream_without_content_length_is_rejected():
    async def body_chunks():
        yield b"1234"
        yield b"56789"

    async def send_request():
        transport = httpx.ASGITransport(app=make_probe_app(body_limit=8))
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await client.post("/echo", content=body_chunks())

    response = asyncio.run(send_request())

    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}


def test_allowed_cors_origin_receives_cors_headers():
    app = make_probe_app(origins=["http://localhost:5173"])
    with TestClient(app) as client:
        response = client.options(
            "/echo",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
    assert "content-type" in response.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in response.headers


def test_allowed_frontend_can_preflight_document_deletion():
    with TestClient(make_probe_app(origins=["http://localhost:5173"])) as client:
        response = client.options(
            "/businesses/1/documents/1",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "DELETE",
                "Access-Control-Request-Headers": "authorization",
            },
        )
    assert response.status_code == 200
    assert "DELETE" in response.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in response.headers


def test_attachment_filename_header_is_exposed_only_to_allowed_origins():
    allowed = "http://localhost:5173"
    with TestClient(make_probe_app(origins=[allowed])) as client:
        response = client.get("/echo", headers={"Origin": allowed})
        assert response.headers["access-control-allow-origin"] == allowed
        assert response.headers["access-control-expose-headers"] == "Content-Disposition"
        denied = client.get("/echo", headers={"Origin": "https://unapproved.example.test"})
        # Browsers cannot read exposed headers without a matching allow-origin.
        assert "access-control-allow-origin" not in denied.headers


def test_rejected_cors_origin_does_not_receive_allow_origin():
    app = make_probe_app(origins=["https://frontend.example.test"])
    with TestClient(app) as client:
        response = client.options(
            "/echo",
            headers={
                "Origin": "https://unapproved.example.test",
                "Access-Control-Request-Method": "POST",
            },
        )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5173", "https://frontend.example.test"],
)
def test_multiple_cors_origins_are_supported(origin):
    origins, credentials = parse_cors_configuration(
        "http://localhost:5173, https://frontend.example.test", "false"
    )
    app = make_probe_app(origins=origins, credentials=credentials)
    with TestClient(app) as client:
        response = client.get("/echo", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_wildcard_origin_with_credentials_is_rejected():
    with pytest.raises(RuntimeError, match=r"cannot contain \*.*credentials"):
        parse_cors_configuration("*", "true")


def test_security_headers_are_added_to_responses():
    with TestClient(make_probe_app()) as client:
        response = client.get("/echo")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["x-frame-options"] == "DENY"
