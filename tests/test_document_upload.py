import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

import httpx
import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette import formparsers

from backend.app.main import JWT_ALGORITHM, JWT_SECRET_KEY, app
from backend.app.models import Document
from backend.app.routers.documents import (
    MAX_DOCUMENT_REQUEST_BYTES,
    get_upload_directory,
)
from backend.app.services.document_validation import MAX_DOCUMENT_BYTES


PDF = b"%PDF-1.7\nfixture"
JPEG = b"\xff\xd8\xff\xe0fixture"
PNG = b"\x89PNG\r\n\x1a\nfixture"
BOUNDARY = "document-test-boundary"
PROFILE = {
    "business_name": "Corner Shop",
    "owner_name": "Profile Contact",
    "business_type": "Retail",
    "monthly_revenue": 12000,
}


@pytest.fixture
def uploads(client, tmp_path):
    directory = tmp_path / "uploads"
    app.dependency_overrides[get_upload_directory] = lambda: directory
    return directory


@pytest.fixture
def upload_path(client, uploads):
    response = client.post("/businesses", json=PROFILE)
    assert response.status_code == 201
    business_id = response.json()["business"]["id"]
    return f"/businesses/{business_id}/documents"


@pytest.fixture
def multipart_files(monkeypatch):
    opened = []
    original = formparsers.SpooledTemporaryFile

    def track_file(*args, **kwargs):
        file = original(*args, **kwargs)
        opened.append(file)
        return file

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_file)
    return opened


def upload(client, path, filename="receipt.pdf", contents=PDF, **kwargs):
    return client.post(path, files={"file": (filename, contents, "application/octet-stream")}, **kwargs)


def multipart_body(contents):
    return (
        f"--{BOUNDARY}\r\nContent-Disposition: form-data; name=\"file\"; "
        'filename="receipt.pdf"\r\n\r\n'
    ).encode() + contents + f"\r\n--{BOUNDARY}--\r\n".encode()


def multipart_headers():
    return {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"}


def sized_pdf(size):
    return PDF + b"a" * (size - len(PDF))


def assert_no_documents(uploads, session_factory):
    assert not any(path.is_file() for path in uploads.rglob("*"))
    with session_factory() as db:
        assert db.scalars(select(Document)).all() == []


@pytest.mark.parametrize(
    ("filename", "file_type", "contents"),
    [("Receipt.PDF", "pdf", PDF), ("receipt.jpg", "jpg", JPEG),
     ("receipt.jpeg", "jpeg", JPEG), ("receipt.png", "png", PNG)],
)
def test_upload_returns_only_public_metadata_and_persists_document(
    client, upload_path, uploads, test_db_session_factory, multipart_files,
    filename, file_type, contents,
):
    response = upload(client, upload_path, filename, contents)
    assert response.status_code == 201
    public = response.json()["document"]
    with test_db_session_factory() as db:
        document = db.get(Document, public["id"])
        assert document is not None
        assert public == {
            "id": document.id,
            "business_id": int(upload_path.split("/")[2]),
            "original_filename": filename,
            "file_type": file_type,
            "file_size": len(contents),
            "processing_status": "uploaded",
            "created_at": document.created_at.isoformat().replace("+00:00", "Z"),
        }
        assert document.business_id == public["business_id"]
        assert document.original_filename == public["original_filename"]
        assert document.file_type == public["file_type"]
        assert document.file_size == public["file_size"]
        assert document.processing_status == "uploaded"
        assert document.extracted_text is None
        assert document.file_path == f"{document.business_id}/{document.stored_filename}"
        assert (uploads / document.file_path).read_bytes() == contents
    assert multipart_files and all(file.closed for file in multipart_files)


def test_repeated_uploads_use_unique_storage_filenames(client, upload_path, test_db_session_factory):
    assert upload(client, upload_path).status_code == 201
    assert upload(client, upload_path).status_code == 201
    with test_db_session_factory() as db:
        filenames = db.scalars(select(Document.stored_filename)).all()
    assert len(set(filenames)) == 2


@pytest.mark.parametrize("authentication", ["missing", "invalid", "expired"])
def test_upload_requires_valid_jwt(
    anonymous_client, upload_path, uploads, test_db_session_factory,
    test_user_factory, multipart_files, authentication,
):
    headers = {}
    if authentication == "invalid":
        headers["Authorization"] = "Bearer invalid-token"
    elif authentication == "expired":
        user_id, _ = test_user_factory("expired-upload@example.test")
        token = jwt.encode(
            {"sub": str(user_id), "exp": datetime.now(timezone.utc) - timedelta(seconds=60)},
            JWT_SECRET_KEY,
            algorithm=JWT_ALGORITHM,
        )
        headers["Authorization"] = f"Bearer {token}"
    response = upload(anonymous_client, upload_path, headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert not multipart_files
    assert_no_documents(uploads, test_db_session_factory)


def test_foreign_and_missing_businesses_get_same_404(
    client, second_user_client, upload_path, uploads, test_db_session_factory, multipart_files,
):
    foreign = upload(second_user_client, upload_path)
    missing = upload(client, "/businesses/999999/documents")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json() == {"detail": "Business not found"}
    assert not multipart_files
    assert_no_documents(uploads, test_db_session_factory)


@pytest.mark.parametrize(
    ("filename", "contents", "status_code"),
    [("report.exe", PDF, 415), ("report.pdf", b"invalid", 415),
     ("report.png", PDF, 415), ("report.pdf", b"", 400), ("../report.pdf", PDF, 400)],
)
def test_upload_rejects_invalid_documents(
    client, upload_path, uploads, test_db_session_factory, filename, contents, status_code,
):
    assert upload(client, upload_path, filename, contents).status_code == status_code
    assert_no_documents(uploads, test_db_session_factory)


@pytest.mark.parametrize("body_kind", ["missing", "wrong_field", "text", "two_files", "invalid", "truncated"])
def test_upload_rejects_malformed_forms_and_closes_partial_files(
    client, upload_path, uploads, test_db_session_factory, multipart_files, body_kind,
):
    if body_kind == "missing":
        kwargs = {"json": {}}
    elif body_kind == "wrong_field":
        kwargs = {"files": {"other": ("receipt.pdf", PDF)}}
    elif body_kind == "text":
        kwargs = {"files": {"file": (None, "not a file")}}
    elif body_kind == "two_files":
        kwargs = {"files": [("file", ("a.pdf", PDF)), ("file", ("b.pdf", PDF))]}
    else:
        body = b"invalid" if body_kind == "invalid" else multipart_body(PDF).rsplit(b"\r\n--", 1)[0]
        kwargs = {"headers": multipart_headers(), "content": body}
    response = client.post(upload_path, **kwargs)
    assert response.status_code == 422
    assert set(response.json()) == {"detail"}
    if body_kind in {"wrong_field", "two_files", "truncated"}:
        assert multipart_files and all(file.closed for file in multipart_files)
    assert_no_documents(uploads, test_db_session_factory)


@pytest.mark.parametrize("size", [1024 * 1024 + 1, MAX_DOCUMENT_BYTES])
def test_upload_accepts_documents_over_global_limit_up_to_exact_file_limit(client, upload_path, size):
    response = upload(client, upload_path, contents=sized_pdf(size))
    assert response.status_code == 201
    assert response.json()["document"]["file_size"] == size


def test_file_limit_rejects_one_byte_over_and_cleans_up_files(
    client, upload_path, uploads, test_db_session_factory, multipart_files,
):
    response = upload(client, upload_path, contents=sized_pdf(MAX_DOCUMENT_BYTES + 1))
    assert response.status_code == 413
    assert response.json() == {"detail": "Document exceeds the 10 MiB limit."}
    assert multipart_files and all(file.closed for file in multipart_files)
    assert_no_documents(uploads, test_db_session_factory)


@pytest.mark.parametrize("length_header", ["correct", "absent", "too_small"])
def test_multipart_body_limit_checks_declared_and_actual_stream_size(
    client, upload_path, uploads, test_db_session_factory, multipart_files, length_header,
):
    body = multipart_body(sized_pdf(MAX_DOCUMENT_REQUEST_BYTES))
    headers = {**multipart_headers(), "Authorization": client.headers["Authorization"]}
    if length_header == "correct":
        headers["Content-Length"] = str(len(body))
    elif length_header == "too_small":
        headers["Content-Length"] = "8"

    async def body_chunks():
        for start in range(0, len(body), 65536):
            yield body[start : start + 65536]

    async def send():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as async_client:
            return await async_client.post(upload_path, headers=headers, content=body_chunks())

    response = asyncio.run(send())
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}
    assert not multipart_files
    assert_no_documents(uploads, test_db_session_factory)


def test_valid_upload_without_content_length(client, upload_path):
    body = multipart_body(sized_pdf(1024 * 1024 + 1))

    async def send():
        async def chunks():
            yield body[:123]
            yield body[123:]

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as async_client:
            return await async_client.post(
                upload_path, content=chunks(),
                headers={**multipart_headers(), "Authorization": client.headers["Authorization"]},
            )

    assert asyncio.run(send()).status_code == 201


def test_global_body_limit_still_applies_to_unrelated_and_nonmultipart_requests(client, upload_path):
    body = multipart_body(sized_pdf(1024 * 1024 + 1))
    assert client.post("/businesses", content=body, headers=multipart_headers()).status_code == 413
    assert client.post(upload_path, content=body).status_code == 413


@pytest.mark.parametrize("padding_location", ["header", "epilogue"])
def test_excessive_multipart_overhead_is_rejected_even_with_a_small_file(
    client, upload_path, uploads, test_db_session_factory, multipart_files, padding_location,
):
    body = multipart_body(PDF)
    padding = b"a" * (64 * 1024 + 1)
    if padding_location == "header":
        body = body.replace(b"\r\n\r\n", b"\r\nX-Padding: " + padding + b"\r\n\r\n", 1)
    else:
        body += padding
    response = client.post(upload_path, headers=multipart_headers(), content=body)
    if padding_location == "header":
        # The multipart parser may reject a malformed long header earlier.
        assert response.status_code in {413, 422}
    else:
        assert response.status_code == 413
        assert response.json() == {"detail": "Multipart overhead exceeds the 64 KiB limit."}
    assert all(file.closed for file in multipart_files)
    assert_no_documents(uploads, test_db_session_factory)


def test_duplicate_content_types_do_not_receive_the_upload_request_budget(client, upload_path):
    headers = [*multipart_headers().items(), ("Content-Type", "application/json")]
    assert client.post(upload_path, headers=headers, content=multipart_body(PDF)).status_code == 422
    large_body = multipart_body(sized_pdf(1024 * 1024 + 1))
    assert client.post(upload_path, headers=headers, content=large_body).status_code == 413


def test_database_commit_failure_rolls_back_and_deletes_the_stored_file(
    client, upload_path, uploads, test_db_session_factory, multipart_files, monkeypatch,
):
    session_class = test_db_session_factory.class_
    original_rollback = session_class.rollback
    rolled_back = []

    def fail_commit(_session):
        assert len(list(uploads.rglob("*.pdf"))) == 1
        raise SQLAlchemyError("Sensitive SQL details")

    def track_rollback(session):
        rolled_back.append(True)
        return original_rollback(session)

    monkeypatch.setattr(session_class, "commit", fail_commit)
    monkeypatch.setattr(session_class, "rollback", track_rollback)
    response = upload(client, upload_path)
    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected document upload error occurred."}
    assert rolled_back == [True]
    assert multipart_files and all(file.closed for file in multipart_files)
    assert_no_documents(uploads, test_db_session_factory)


def test_storage_failure_cleans_up_and_creates_no_database_record(
    client, upload_path, uploads, test_db_session_factory, multipart_files, monkeypatch,
):
    def fail_publish(source, _destination):
        assert Path(source).read_bytes() == PDF
        raise OSError("Sensitive filesystem details")

    if os.name == "nt":
        monkeypatch.setattr(Path, "rename", fail_publish)
    else:
        monkeypatch.setattr(os, "link", fail_publish)

    response = upload(client, upload_path)
    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected document upload error occurred."}
    assert multipart_files and all(file.closed for file in multipart_files)
    assert_no_documents(uploads, test_db_session_factory)


def test_openapi_documents_multipart_bearer_and_responses():
    operation = app.openapi()["paths"]["/businesses/{business_id}/documents"]["post"]
    assert operation["security"] == [{"HTTPBearer": []}]
    assert operation["requestBody"]["required"] is True
    schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["file"]
    assert schema["properties"]["file"] == {"type": "string", "format": "binary"}
    assert set(operation["responses"]) == {"201", "400", "401", "404", "413", "415", "422", "500"}
