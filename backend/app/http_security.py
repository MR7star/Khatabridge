from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import compile_path
from starlette._utils import get_route_path


DEFAULT_MAX_REQUEST_BODY_BYTES = 1_048_576
MAX_REQUEST_BODY_BYTES_ENV = "MAX_REQUEST_BODY_BYTES"


def validate_max_request_body_bytes(value: str | None) -> int:
    if value is None:
        return DEFAULT_MAX_REQUEST_BODY_BYTES
    try:
        limit = int(value.strip())
    except (AttributeError, ValueError):
        raise RuntimeError(
            f"{MAX_REQUEST_BODY_BYTES_ENV} must be a positive integer"
        ) from None
    if limit <= 0:
        raise RuntimeError(f"{MAX_REQUEST_BODY_BYTES_ENV} must be a positive integer")
    return limit


def parse_cors_configuration(
    origins_value: str | None, credentials_value: str | None
) -> tuple[list[str], bool]:
    raw_credentials = (credentials_value or "false").strip().lower()
    if raw_credentials not in {"true", "false"}:
        raise RuntimeError("CORS_ALLOW_CREDENTIALS must be true or false")
    allow_credentials = raw_credentials == "true"

    origins = [origin.strip() for origin in (origins_value or "").split(",")]
    origins = [origin for origin in origins if origin]
    if "*" in origins and allow_credentials:
        raise RuntimeError(
            "CORS_ALLOWED_ORIGINS cannot contain * when credentials are enabled"
        )
    for origin in origins:
        if origin == "*":
            continue
        try:
            parsed = urlsplit(origin)
            valid_port = parsed.port is None or 1 <= parsed.port <= 65535
        except ValueError:
            parsed = None
            valid_port = False
        if (
            parsed is None
            or parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or not parsed.hostname
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
            or not valid_port
        ):
            raise RuntimeError(
                "CORS_ALLOWED_ORIGINS must contain comma-separated HTTP(S) origins"
            )
    return origins, allow_credentials


def configure_cors(
    app: FastAPI, allowed_origins: list[str], allow_credentials: bool
) -> None:
    if "*" in allowed_origins and allow_credentials:
        raise RuntimeError(
            "CORS_ALLOWED_ORIGINS cannot contain * when credentials are enabled"
        )
    if allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=allow_credentials,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["Content-Disposition"],
        )


async def _send_error(send, status_code: int, detail: str) -> None:
    body = ('{"detail":"' + detail + '"}').encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class RequestBodyLimitMiddleware:
    """Buffer at most the configured limit and reject larger bodies before parsing."""

    def __init__(
        self, app, max_bytes: int, *, multipart_post_limits: dict[str, int] | None = None
    ):
        self.app = app
        self.max_bytes = max_bytes
        self.multipart_post_limits = [
            (compile_path(path)[0], limit)
            for path, limit in (multipart_post_limits or {}).items()
        ]

    def _request_limit(self, scope) -> int:
        content_types = [
            value.partition(b";")[0].strip().lower()
            for name, value in scope.get("headers", [])
            if name.lower() == b"content-type"
        ]
        if scope["method"] == "POST" and content_types == [b"multipart/form-data"]:
            path = get_route_path(scope)
            for pattern, limit in self.multipart_post_limits:
                if pattern.fullmatch(path):
                    return limit
        return self.max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        max_bytes = self._request_limit(scope)
        content_lengths = [
            value
            for name, value in scope.get("headers", [])
            if name.lower() == b"content-length"
        ]
        if content_lengths:
            if len(content_lengths) != 1:
                await _send_error(send, 400, "Invalid Content-Length")
                return
            try:
                declared_length = int(content_lengths[0].decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                await _send_error(send, 400, "Invalid Content-Length")
                return
            if declared_length < 0:
                await _send_error(send, 400, "Invalid Content-Length")
                return
            if declared_length > max_bytes:
                await _send_error(send, 413, "Request body too large")
                return

        buffered_body = bytearray()
        body_size = 0
        body_complete = False
        client_disconnected = False
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                client_disconnected = True
                break
            if message["type"] != "http.request":
                continue

            chunk = message.get("body", b"")
            if body_size + len(chunk) > max_bytes:
                await _send_error(send, 413, "Request body too large")
                return
            buffered_body.extend(chunk)
            body_size += len(chunk)
            if not message.get("more_body", False):
                body_complete = True
                break

        body_replayed = False

        async def replay_receive():
            nonlocal body_replayed
            if not body_replayed:
                body_replayed = True
                return {
                    "type": "http.request",
                    "body": bytes(buffered_body),
                    "more_body": not body_complete,
                }
            if client_disconnected:
                return {"type": "http.disconnect"}
            return await receive()

        await self.app(scope, replay_receive, send)


class SecurityHeadersMiddleware:
    HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"x-frame-options", b"DENY"),
    )

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_security_headers(message):
            if message["type"] == "http.response.start":
                existing = {
                    name.lower() for name, _value in message.get("headers", [])
                }
                message["headers"] = list(message.get("headers", [])) + [
                    (name, value)
                    for name, value in self.HEADERS
                    if name not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_with_security_headers)
