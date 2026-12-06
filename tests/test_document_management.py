import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from urllib.parse import unquote

import jwt
import pytest
from sqlalchemy.exc import SQLAlchemyError

from backend.app.main import JWT_ALGORITHM, JWT_SECRET_KEY, app
from backend.app.models import Document
from backend.app.routers.documents import get_upload_directory
from backend.app.services import document_storage


PDF = b"%PDF-1.7\nfixture"
JPEG = b"\xff\xd8\xff\xe0fixture"
PNG = b"\x89PNG\r\n\x1a\nfixture"
PUBLIC_FIELDS = {
    "id", "business_id", "original_filename", "file_type", "file_size",
    "processing_status", "created_at",
}


@pytest.fixture
def uploads(client, tmp_path):
    directory = tmp_path / "uploads"
    app.dependency_overrides[get_upload_directory] = lambda: directory
    return directory


def create_business(client):
    response = client.post("/businesses", json={
        "business_name": "Test Shop",
        "owner_name": "Profile Contact",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    })
    assert response.status_code == 201
    return f"/businesses/{response.json()['business']['id']}/documents"


@pytest.fixture
def collection(client, uploads):
    return create_business(client)


def upload(client, collection, name="receipt.pdf", contents=PDF):
    response = client.post(collection, files={"file": (name, contents)})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def update_document(session_factory, document_id, **fields):
    with session_factory() as db:
        document = db.get(Document, document_id)
        for name, value in fields.items():
            setattr(document, name, value)
        db.commit()


def get_file(session_factory, uploads, document_id):
    with session_factory() as db:
        return uploads / db.get(Document, document_id).file_path


def test_empty_document_collection(client, collection):
    response = client.get(collection)
    assert response.status_code == 200
    assert response.json() == {
        "items": [], "page": 1, "page_size": 20, "total_items": 0,
        "total_pages": 0, "has_next": False, "has_previous": False,
    }


def test_pagination_orders_by_newest_timestamp_then_highest_id(
    client, collection, test_db_session_factory,
):
    first, second, third = [upload(client, collection) for _ in range(3)]
    timestamp = datetime(2026, 12, 6, tzinfo=timezone.utc)
    for item, created in [(first, timestamp), (second, timestamp),
                          (third, timestamp - timedelta(days=1))]:
        update_document(test_db_session_factory, item["id"], created_at=created)

    first_page = client.get(collection, params={"page_size": 2}).json()
    assert [item["id"] for item in first_page["items"]] == [second["id"], first["id"]]
    assert all(set(item) == PUBLIC_FIELDS for item in first_page["items"])
    assert first_page["total_items"] == 3
    assert first_page["total_pages"] == 2
    assert first_page["has_next"] is True
    assert first_page["has_previous"] is False

    second_page = client.get(collection, params={"page_size": 2, "page": 2}).json()
    assert [item["id"] for item in second_page["items"]] == [third["id"]]
    assert second_page["page"] == 2 and second_page["page_size"] == 2
    assert second_page["has_next"] is False and second_page["has_previous"] is True

    beyond = client.get(collection, params={"page_size": 2, "page": 999}).json()
    assert beyond["items"] == [] and beyond["total_items"] == 3
    assert beyond["has_next"] is False and beyond["has_previous"] is True
    assert client.get(collection, params={"page_size": 100}).status_code == 200


@pytest.mark.parametrize("params", [
    {"page": 0}, {"page": "bad"}, {"page_size": 0}, {"page_size": 101},
    {"processing_status": "pending"}, {"file_type": "PDF"}, {"file_type": ""},
])
def test_invalid_pagination_and_filters_are_rejected(client, collection, params):
    response = client.get(collection, params=params)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", next(iter(params))]


def test_filters_intersect_before_pagination(client, collection, test_db_session_factory):
    pdf = upload(client, collection)
    completed_png = upload(client, collection, "done.png", PNG)
    uploaded_png = upload(client, collection, "waiting.png", PNG)
    for item in [pdf, completed_png]:
        update_document(test_db_session_factory, item["id"], processing_status="completed")

    for params, expected in [
        ({"processing_status": "completed"}, {pdf["id"], completed_png["id"]}),
        ({"file_type": "png"}, {completed_png["id"], uploaded_png["id"]}),
        ({"processing_status": "completed", "file_type": "png", "page_size": 1},
         {completed_png["id"]}),
        ({"processing_status": "failed"}, set()),
    ]:
        response = client.get(collection, params=params)
        assert response.status_code == 200
        result = response.json()
        assert {item["id"] for item in result["items"]} == expected
        assert result["total_items"] == len(expected)


def test_list_and_individual_operations_are_isolated_by_business(client, collection):
    other_collection = create_business(client)
    own = upload(client, collection)
    other = upload(client, other_collection)
    assert [item["id"] for item in client.get(collection).json()["items"]] == [own["id"]]
    assert [item["id"] for item in client.get(other_collection).json()["items"]] == [other["id"]]

    for method, suffix in [("GET", ""), ("GET", "/download"), ("DELETE", "")]:
        denied = client.request(method, f"{collection}/{other['id']}{suffix}")
        missing = client.request(method, f"{collection}/999999{suffix}")
        assert denied.status_code == missing.status_code == 404
        assert denied.json() == missing.json() == {"detail": "Document not found"}
    assert client.get(f"{other_collection}/{other['id']}/download").content == PDF


def test_metadata_excludes_internal_fields_even_when_extracted_text_exists(
    client, collection, test_db_session_factory,
):
    created = upload(client, collection)
    update_document(test_db_session_factory, created["id"], processing_status="completed",
                    extracted_text="Sensitive document contents")
    response = client.get(f"{collection}/{created['id']}")
    assert response.status_code == 200
    expected = {**created, "processing_status": "completed"}
    assert response.json() == {"document": expected}
    assert set(response.json()["document"]) == PUBLIC_FIELDS


@pytest.mark.parametrize(("name", "contents", "media_type"), [
    ("receipt.pdf", PDF, "application/pdf"), ("receipt.jpg", JPEG, "image/jpeg"),
    ("receipt.jpeg", JPEG, "image/jpeg"), ("reçu été.png", PNG, "image/png"),
])
def test_download_streams_original_file_with_private_attachment_headers(
    client, collection, monkeypatch, name, contents, media_type,
):
    created = upload(client, collection, name, contents)
    original_open = document_storage.open_document
    opened = []

    class BoundedHandle:
        def __init__(self, file):
            self.file = file

        def read(self, size=-1):
            assert 0 < size <= 64 * 1024
            return self.file.read(size)

        def close(self):
            self.file.close()

    def track_file(*args, **kwargs):
        file = original_open(*args, **kwargs)
        opened.append(file)
        return BoundedHandle(file)

    monkeypatch.setattr(document_storage, "open_document", track_file)
    response = client.get(f"{collection}/{created['id']}/download")
    assert response.status_code == 200
    assert response.content == contents
    assert response.headers["content-type"] == media_type
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "\r" not in disposition and "\n" not in disposition
    assert unquote(disposition.split("filename*=UTF-8''")[1]) == name
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-length"] == str(len(contents))
    assert response.headers["x-content-type-options"] == "nosniff"
    assert opened and opened[0].closed


def test_missing_file_yields_404_on_download_and_still_allows_deletion(
    client, collection, uploads, test_db_session_factory,
):
    document_id = upload(client, collection)["id"]
    path = f"{collection}/{document_id}"
    get_file(test_db_session_factory, uploads, document_id).unlink()
    assert client.get(f"{path}/download").json() == {"detail": "Document not found"}
    assert client.get(f"{path}/download").status_code == 404
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("malformed_path", ["../outside.pdf", "wrong_business"])
def test_unsafe_database_paths_are_rejected_for_download_and_deletion(
    client, collection, uploads, test_db_session_factory, malformed_path,
):
    document_id = upload(client, collection)["id"]
    other_id = upload(client, create_business(client))["id"]
    other_file = get_file(test_db_session_factory, uploads, other_id)
    outside = uploads.parent / "outside.pdf"
    outside.write_bytes(b"outside")
    if malformed_path == "wrong_business":
        malformed_path = other_file.relative_to(uploads).as_posix()
    update_document(test_db_session_factory, document_id, file_path=malformed_path)

    path = f"{collection}/{document_id}"
    for response in [client.get(f"{path}/download"), client.delete(path)]:
        assert response.status_code == 500
        assert response.json() == {"detail": "An unexpected document management error occurred."}
    assert outside.read_bytes() == b"outside" and other_file.read_bytes() == PDF
    assert client.get(path).status_code == 200


def test_linked_business_directory_is_rejected_for_download_and_deletion(
    client, collection, uploads, test_db_session_factory,
):
    document_id = upload(client, collection)["id"]
    stored = get_file(test_db_session_factory, uploads, document_id)
    outside = uploads.parent / "outside"
    stored.parent.rename(outside)
    if os.name == "nt":
        from _winapi import CreateJunction

        CreateJunction(str(outside), str(stored.parent))
    else:
        stored.parent.symlink_to(outside, target_is_directory=True)

    path = f"{collection}/{document_id}"
    assert client.get(f"{path}/download").status_code == 500
    assert client.delete(path).status_code == 500
    assert (outside / stored.name).read_bytes() == PDF
    assert client.get(path).status_code == 200


def test_successful_deletion_removes_only_the_requested_document(
    client, collection, uploads, test_db_session_factory,
):
    document_id = upload(client, collection)["id"]
    other_id = upload(client, collection)["id"]
    target = get_file(test_db_session_factory, uploads, document_id)
    other = get_file(test_db_session_factory, uploads, other_id)
    path = f"{collection}/{document_id}"

    response = client.delete(path)
    assert response.status_code == 204 and response.content == b""
    assert not target.exists() and other.read_bytes() == PDF
    assert not list(target.parent.joinpath(".deleting").iterdir())
    with test_db_session_factory() as db:
        assert db.get(Document, document_id) is None
        assert db.get(Document, other_id) is not None
    assert client.delete(path).status_code == 404


def test_processing_document_is_not_removed(client, collection, uploads, test_db_session_factory):
    document_id = upload(client, collection)["id"]
    update_document(test_db_session_factory, document_id, processing_status="processing")
    path = f"{collection}/{document_id}"
    response = client.delete(path)
    assert response.status_code == 409
    assert response.json() == {"detail": "Document is being processed."}
    assert get_file(test_db_session_factory, uploads, document_id).read_bytes() == PDF
    assert client.get(path).json()["document"]["processing_status"] == "processing"


def test_failed_database_commit_restores_the_file_and_rolls_back(
    client, collection, uploads, test_db_session_factory, monkeypatch,
):
    document_id = upload(client, collection)["id"]
    target = get_file(test_db_session_factory, uploads, document_id)
    staged = target.parent / ".deleting" / target.name
    session_class = test_db_session_factory.class_
    rollback = session_class.rollback
    rollbacks = []

    def fail_commit(_session):
        assert not target.exists()
        assert staged.read_bytes() == PDF
        raise SQLAlchemyError("Private SQL information")

    def record_rollback(session):
        rollbacks.append(True)
        return rollback(session)

    monkeypatch.setattr(session_class, "commit", fail_commit)
    monkeypatch.setattr(session_class, "rollback", record_rollback)
    path = f"{collection}/{document_id}"
    response = client.delete(path)
    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected document management error occurred."}
    assert rollbacks == [True]
    assert target.read_bytes() == PDF and not staged.exists()
    assert client.get(path).status_code == 200


def test_filesystem_failure_before_commit_leaves_file_and_row_intact(
    client, collection, uploads, test_db_session_factory, monkeypatch,
):
    document_id = upload(client, collection)["id"]
    target = get_file(test_db_session_factory, uploads, document_id)
    path = f"{collection}/{document_id}"

    def fail_rename(_source, _destination):
        raise OSError("Private filesystem path")

    monkeypatch.setattr(type(target), "rename", fail_rename)
    response = client.delete(path)
    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected document management error occurred."}
    assert target.read_bytes() == PDF
    assert client.get(path).status_code == 200


def test_failed_restore_keeps_private_staging_and_logs_without_details(
    client, collection, uploads, test_db_session_factory, monkeypatch, caplog,
):
    from backend.app.services.document_reconciliation import reconcile_document_storage

    document_id = upload(client, collection)["id"]
    target = get_file(test_db_session_factory, uploads, document_id)
    path = f"{collection}/{document_id}"

    def fail_commit(_session):
        raise SQLAlchemyError("Private SQL details")

    def fail_restore(*_args, **_kwargs):
        raise OSError("Private restore details")

    monkeypatch.setattr(test_db_session_factory.class_, "commit", fail_commit)
    monkeypatch.setattr(document_storage, "restore_staged_document", fail_restore)
    assert client.delete(path).status_code == 500
    assert client.get(path).status_code == 200
    assert client.get(f"{path}/download").status_code == 404
    with test_db_session_factory() as db:
        report = reconcile_document_storage(db, upload_directory=uploads)
    assert [item.document_id for item in report.missing_files] == [document_id]
    assert [item.document_id for item in report.staged_deletions] == [document_id]
    assert "file restoration failed" in caplog.text
    assert "Private restore details" not in caplog.text


def test_cleanup_failure_after_commit_leaves_file_private_and_logs_without_details(
    client, collection, uploads, test_db_session_factory, monkeypatch, caplog,
):
    document_id = upload(client, collection)["id"]
    target = get_file(test_db_session_factory, uploads, document_id)
    path = f"{collection}/{document_id}"

    def fail_unlink(*_args, **_kwargs):
        raise OSError("Private cleanup details")

    monkeypatch.setattr(document_storage, "delete_document", fail_unlink)
    response = client.delete(path)
    assert response.status_code == 204 and response.content == b""
    assert client.get(f"{path}/download").status_code == 404
    assert not target.exists()
    assert (target.parent / ".deleting" / target.name).read_bytes() == PDF
    assert "staging cleanup failed" in caplog.text
    assert "Private cleanup details" not in caplog.text


def test_download_rejects_size_mismatch_before_sending_the_file(
    client, collection, uploads, test_db_session_factory,
):
    document_id = upload(client, collection)["id"]
    get_file(test_db_session_factory, uploads, document_id).write_bytes(PDF[:-1])
    response = client.get(f"{collection}/{document_id}/download")
    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected document management error occurred."}


@pytest.mark.skipif(os.name != "nt", reason="Windows file-sharing semantics")
def test_open_document_blocks_windows_deletion_until_download_closes(
    client, collection, uploads, test_db_session_factory,
):
    document_id = upload(client, collection)["id"]
    path = f"{collection}/{document_id}"
    target = get_file(test_db_session_factory, uploads, document_id)
    with document_storage.open_document(target.relative_to(uploads).as_posix(),
                                        upload_directory=uploads) as file:
        response = client.delete(path)
        assert response.status_code == 409
        assert response.json()["detail"] == "Document file is busy. Retry deletion."
        assert file.read() == PDF
        assert client.get(path).status_code == 200
    assert client.delete(path).status_code == 204


def test_overlapping_sqlite_deletions_cannot_remove_a_staged_file_twice(
    client, collection, uploads, test_db_session_factory, monkeypatch,
):
    if test_db_session_factory.kw["bind"].dialect.name != "sqlite":
        pytest.skip("SQLite fallback test; PostgreSQL locks the document row before staging")
    document_id = upload(client, collection)["id"]
    path = f"{collection}/{document_id}"
    target = get_file(test_db_session_factory, uploads, document_id)
    stage = document_storage.stage_document_deletion
    staged = Event()
    resume = Event()

    def pause_after_staging(*args, **kwargs):
        result = stage(*args, **kwargs)
        if result:
            staged.set()
            assert resume.wait(5)
        return result

    monkeypatch.setattr(document_storage, "stage_document_deletion", pause_after_staging)
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(client.delete, path)
        try:
            assert staged.wait(5)
            assert client.delete(path).status_code == 409
        finally:
            resume.set()
        assert first.result(timeout=5).status_code == 204
    assert client.delete(path).status_code == 404
    assert not target.exists() and not list((target.parent / ".deleting").iterdir())


@pytest.mark.parametrize("operation", ["list", "read", "download", "delete"])
@pytest.mark.parametrize("auth_state", ["missing", "invalid", "expired", "foreign"])
def test_every_management_operation_requires_valid_jwt_and_business_ownership(
    client, collection, anonymous_client, second_user_client, test_user_factory,
    operation, auth_state,
):
    document_id = upload(client, collection)["id"]
    path = collection if operation == "list" else f"{collection}/{document_id}"
    if operation == "download":
        path += "/download"
    method = "DELETE" if operation == "delete" else "GET"
    headers = {}
    if auth_state == "invalid":
        headers["Authorization"] = "Bearer invalid-token"
    if auth_state == "expired":
        user_id, _ = test_user_factory("expired-user@example.test")
        token = jwt.encode({"sub": str(user_id), "exp": datetime.now(timezone.utc) - timedelta(minutes=2)},
                           JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)
        headers["Authorization"] = f"Bearer {token}"
    caller = second_user_client if auth_state == "foreign" else anonymous_client
    response = caller.request(method, path, headers=headers)
    assert response.status_code == (404 if auth_state == "foreign" else 401)
    assert client.get(f"{collection}/{document_id}/download").content == PDF


def test_document_management_openapi_documents_private_responses_and_authentication():
    paths = app.openapi()["paths"]
    collection = paths["/businesses/{business_id}/documents"]["get"]
    detail = paths["/businesses/{business_id}/documents/{document_id}"]
    download = paths["/businesses/{business_id}/documents/{document_id}/download"]["get"]
    for operation in [collection, detail["get"], detail["delete"], download]:
        assert operation["security"] == [{"HTTPBearer": []}]
    assert "content" not in detail["delete"]["responses"]["204"]
    assert set(download["responses"]["200"]["content"]) == {
        "application/pdf", "image/jpeg", "image/png",
    }
