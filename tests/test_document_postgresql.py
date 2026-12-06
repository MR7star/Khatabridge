"""Opt-in tests. All mutations are confined to a new schema in khatabridge_test."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.main import app, get_db, get_rate_limit_store
from backend.app.models import Business, Document
from backend.app.routers.documents import get_upload_directory
from backend.app.services import document_storage
from backend.app.services.document_reconciliation import reconcile_document_storage
from test_document_lifecycle import (
    FINANCIAL_FIXTURE,
    create_owned_business,
    exercise_document_lifecycle,
    register_and_login,
    upload_receipt,
)


TEST_DATABASE_NAME = "khatabridge_test"
TEST_DRIVER = "postgresql+psycopg"
DEADLINE = 10


def dedicated_test_url(value):
    try:
        url = make_url(value)
    except Exception:
        raise ValueError("TEST_DATABASE_URL is invalid.") from None
    if url.drivername != TEST_DRIVER or url.database != TEST_DATABASE_NAME or not url.host:
        raise ValueError("TEST_DATABASE_URL must target PostgreSQL khatabridge_test.")
    return url


def verify_test_database(dbapi_connection, _connection_record):
    try:
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SELECT pg_catalog.current_database()")
            database = cursor.fetchone()
        dbapi_connection.rollback()
    except Exception:
        raise RuntimeError("Could not verify the connected PostgreSQL test database.") from None
    if database != (TEST_DATABASE_NAME,):
        raise RuntimeError("Connected database is not khatabridge_test.")


@pytest.fixture(scope="module")
def postgres_engine():
    configured = os.environ.get("TEST_DATABASE_URL")
    if not configured:
        pytest.skip("Set TEST_DATABASE_URL for the dedicated PostgreSQL integration suite.")
    try:
        url = dedicated_test_url(configured)
    except ValueError as exc:
        pytest.fail(str(exc), pytrace=False)
    schema = f"kb_documents_{uuid4().hex}"
    engine = create_engine(
        url, hide_parameters=True, pool_timeout=5,
        connect_args={
            "connect_timeout": 5,
            "options": (
                f"-c search_path={schema},pg_catalog -c statement_timeout=8000 "
                "-c lock_timeout=5000 -c idle_in_transaction_session_timeout=15000"
            ),
        },
    )
    event.listen(engine, "connect", verify_test_database, insert=True)
    created = False
    try:
        try:
            with engine.begin() as connection:
                connection.execute(CreateSchema(schema))
            created = True
        except (SQLAlchemyError, RuntimeError):
            # Report outside the exception handler so pytest cannot print the
            # driver's connection diagnostics alongside this message.
            pass
        if not created:
            pytest.fail("Could not verify or create an isolated schema in khatabridge_test.", pytrace=False)

        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT current_schema()")) == schema
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield engine
    finally:
        try:
            if created:
                with engine.begin() as connection:
                    connection.execute(DropSchema(schema, cascade=True))
        finally:
            engine.dispose()


@pytest.fixture
def pg_api(postgres_engine, test_rate_limit_store, tmp_path):
    sessions = sessionmaker(postgres_engine)
    uploads = tmp_path / "uploads"

    def session_dependency():
        with sessions() as db:
            yield db

    overrides = {
        get_db: session_dependency,
        get_rate_limit_store: lambda: test_rate_limit_store,
        get_upload_directory: lambda: uploads,
    }
    app.dependency_overrides.update(overrides)
    try:
        with TestClient(app) as client:
            yield client, sessions, uploads
    finally:
        for dependency in overrides:
            app.dependency_overrides.pop(dependency, None)


@pytest.fixture
def owned_document(pg_api):
    client, sessions, uploads = pg_api
    headers = register_and_login(client, "owner")
    business = create_owned_business(client, headers)
    document = upload_receipt(client, headers, business)
    with sessions() as db:
        stored_file = uploads / db.get(Document, document["id"]).file_path
    path = f"/businesses/{business}/documents/{document['id']}"
    return headers, document["id"], path, stored_file


@pytest.mark.parametrize("value", [
    "postgresql+psycopg://localhost/khatabridge",
    "postgresql+psycopg://localhost/another_test",
    "sqlite:///:memory:",
])
def test_dedicated_suite_refuses_other_database_urls(value):
    with pytest.raises(ValueError, match="must target PostgreSQL khatabridge_test"):
        dedicated_test_url(value)


def test_identity_guard_rejects_a_connection_to_the_application_database():
    connection = Mock()
    cursor = Mock()
    cursor.fetchone.return_value = ("khatabridge",)
    connection.cursor.return_value = nullcontext(cursor)
    with pytest.raises(RuntimeError, match="Connected database is not khatabridge_test"):
        verify_test_database(connection, None)
    cursor.execute.assert_called_once_with("SELECT pg_catalog.current_database()")
    connection.rollback.assert_called_once_with()


def test_alembic_document_schema_and_database_constraints(postgres_engine):
    schema = inspect(postgres_engine)
    assert "documents" in schema.get_table_names()
    assert {index["name"] for index in schema.get_indexes("documents")} >= {"ix_documents_business_id"}
    assert any(key["constrained_columns"] == ["business_id"] and key["referred_table"] == "businesses"
               and key["options"]["ondelete"] == "CASCADE" for key in schema.get_foreign_keys("documents"))
    assert any(key["column_names"] == ["stored_filename"] for key in schema.get_unique_constraints("documents"))
    columns = {column["name"]: column for column in schema.get_columns("documents")}
    assert columns["created_at"]["type"].timezone is True

    sessions = sessionmaker(postgres_engine)
    with sessions.begin() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "22fb20a4dbf9"
        business = Business(business_name="Test", owner_name="Test", business_type="Retail", monthly_revenue=0)
        db.add(business)
        db.flush()
        filename = f"{uuid4().hex}.pdf"
        base = dict(business_id=business.id, original_filename="fixture.pdf", stored_filename=filename,
                    file_path=f"{business.id}/{filename}", file_type="pdf", file_size=1)
        document = Document(**base)
        db.add(document)
        db.flush()
        assert document.created_at.utcoffset() is not None
        assert document.created_at == db.scalar(text("SELECT transaction_timestamp()"))
        assert document.processing_status == "uploaded"
        assert document.extracted_text is None

        invalid_cases = [
            ({"business_id": -1}, "23503"),
            ({"file_size": 0}, "23514"),
            ({"file_type": "exe"}, "23514"),
            ({"processing_status": "invalid"}, "23514"),
            ({"stored_filename": filename}, "23505"),
        ]
        for changes, expected_sqlstate in invalid_cases:
            with pytest.raises(IntegrityError) as error:
                with db.begin_nested():
                    row = {**base, "stored_filename": f"{uuid4().hex}.pdf", **changes}
                    db.add(Document(**row))
                    db.flush()
            assert error.value.orig.sqlstate == expected_sqlstate

        db.execute(delete(Business).where(Business.id == business.id))
        assert db.scalar(select(Document.id).where(Document.id == document.id)) is None


def test_real_postgresql_document_lifecycle(pg_api):
    exercise_document_lifecycle(*pg_api)


def test_database_cascade_leaves_a_physical_file_for_reconciliation(pg_api, owned_document):
    _, sessions, uploads = pg_api
    _, doc_id, _, stored_file = owned_document
    with sessions.begin() as db:
        business_id = db.get(Document, doc_id).business_id
        db.execute(delete(Business).where(Business.id == business_id))

    with sessions() as db:
        assert db.get(Document, doc_id) is None
        report = reconcile_document_storage(db, upload_directory=uploads)
    assert stored_file.read_bytes() == FINANCIAL_FIXTURE
    assert [entry.relative_path for entry in report.orphaned_files] == [
        stored_file.relative_to(uploads).as_posix()
    ]


def test_simultaneous_deletes_wait_for_real_postgresql_row_lock(pg_api, owned_document, monkeypatch):
    client, sessions, _ = pg_api
    headers, doc_id, path, stored_file = owned_document
    locked = Event()
    release = Event()
    second_started = Event()
    second_backend = []
    stage = document_storage.stage_document_deletion

    def hold_lock(*args, **kwargs):
        staged = stage(*args, **kwargs)
        if staged:
            locked.set()
            assert release.wait(DEADLINE)
        return staged

    def observe_lock_query(connection, _cursor, statement, *_args):
        if "FOR UPDATE" in statement:
            second_backend.append(connection.connection.driver_connection.info.backend_pid)
            second_started.set()

    monkeypatch.setattr(document_storage, "stage_document_deletion", hold_lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.delete, path, headers=headers)
        engine = sessions.kw["bind"]
        try:
            assert locked.wait(DEADLINE)
            with sessions() as db:
                with pytest.raises(OperationalError) as error:
                    db.scalar(select(Document).where(Document.id == doc_id).with_for_update(nowait=True))
                assert error.value.orig.sqlstate == "55P03"

            event.listen(engine, "before_cursor_execute", observe_lock_query)
            second = pool.submit(client.delete, path, headers=headers)
            assert second_started.wait(3)
            deadline = monotonic() + 3
            with sessions() as observer:
                while monotonic() < deadline:
                    blocked = observer.scalar(
                        text("SELECT cardinality(pg_catalog.pg_blocking_pids(:pid))"),
                        {"pid": second_backend[0]},
                    )
                    if blocked:
                        break
                    sleep(0.02)
                else:
                    pytest.fail("PostgreSQL did not report the second delete waiting on a lock.")
            assert not second.done()
        finally:
            release.set()
            if event.contains(engine, "before_cursor_execute", observe_lock_query):
                event.remove(engine, "before_cursor_execute", observe_lock_query)
        assert first.result(timeout=DEADLINE).status_code == 204
        assert second.result(timeout=DEADLINE).status_code == 404
    with sessions() as db:
        assert db.scalar(select(Document).where(Document.id == doc_id).with_for_update(nowait=True)) is None
    assert not stored_file.exists()


def test_download_and_delete_overlap_safely(pg_api, owned_document, monkeypatch):
    client, sessions, _ = pg_api
    headers, doc_id, path, stored_file = owned_document
    opened = Event()
    release = Event()
    open_document = document_storage.open_document

    def hold_download(*args, **kwargs):
        file = open_document(*args, **kwargs)
        opened.set()
        if not release.wait(DEADLINE):
            file.close()
            pytest.fail("Download was not released in time.")
        return file

    monkeypatch.setattr(document_storage, "open_document", hold_download)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.get, f"{path}/download", headers=headers)
        try:
            assert opened.wait(DEADLINE)
            deletion = client.delete(path, headers=headers)
            if deletion.status_code == 409:
                assert os.name == "nt"
                assert deletion.json()["detail"] == "Document file is busy. Retry deletion."
                assert stored_file.exists()
                with sessions() as db:
                    assert db.get(Document, doc_id) is not None
            else:
                assert deletion.status_code == 204
                assert not stored_file.exists()
        finally:
            release.set()
        download = future.result(timeout=DEADLINE)
    assert download.status_code == 200 and download.content == FINANCIAL_FIXTURE
    if deletion.status_code == 409:
        assert client.delete(path, headers=headers).status_code == 204
    assert client.get(f"{path}/download", headers=headers).status_code == 404


def test_concurrent_uploads_with_identical_names_preserve_business_isolation(pg_api):
    client, sessions, uploads = pg_api
    a = register_and_login(client, "owner")
    b = register_and_login(client, "other")
    a_business = create_owned_business(client, a)
    b_business = create_owned_business(client, b)
    start = Barrier(4, timeout=DEADLINE)

    def submit(headers, business):
        start.wait()
        return client.post(f"/businesses/{business}/documents", headers=headers,
                           files={"file": ("receipt.pdf", FINANCIAL_FIXTURE)})

    requests = [(a, a_business), (a, a_business), (b, b_business), (b, a_business)]
    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        futures = [pool.submit(submit, *request) for request in requests]
        results = [future.result(timeout=DEADLINE) for future in futures]
    assert [response.status_code for response in results] == [201, 201, 201, 404]
    with sessions() as db:
        rows = db.scalars(select(Document).where(Document.business_id.in_([a_business, b_business]))).all()
        assert len(rows) == len({row.stored_filename for row in rows}) == 3
        assert {row.original_filename for row in rows} == {"receipt.pdf"}
        assert sum(row.business_id == a_business for row in rows) == 2
        assert all((uploads / row.file_path).read_bytes() == FINANCIAL_FIXTURE for row in rows)
    assert client.get(f"/businesses/{b_business}/documents", headers=a).status_code == 404


def test_processing_status_blocks_postgresql_deletion(pg_api, owned_document):
    client, sessions, _ = pg_api
    headers, doc_id, path, stored_file = owned_document
    with sessions.begin() as db:
        db.get(Document, doc_id).processing_status = "processing"
    assert client.delete(path, headers=headers).status_code == 409
    assert stored_file.read_bytes() == FINANCIAL_FIXTURE
    with sessions.begin() as db:
        db.scalar(select(Document).where(Document.id == doc_id).with_for_update(nowait=True)).processing_status = "completed"
    assert client.delete(path, headers=headers).status_code == 204


def test_postgresql_delete_rollback_restores_file_and_releases_row_lock(pg_api, owned_document, monkeypatch):
    client, sessions, _ = pg_api
    headers, doc_id, path, stored_file = owned_document

    def fail_commit(_session):
        assert not stored_file.exists()
        raise SQLAlchemyError("Injected transaction failure")

    with monkeypatch.context() as patch:
        patch.setattr(sessions.class_, "commit", fail_commit)
        assert client.delete(path, headers=headers).status_code == 500
    assert stored_file.read_bytes() == FINANCIAL_FIXTURE
    with sessions() as db:
        assert db.scalar(select(Document).where(Document.id == doc_id).with_for_update(nowait=True)) is not None
    assert client.delete(path, headers=headers).status_code == 204
