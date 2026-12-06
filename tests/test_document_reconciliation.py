import os
from dataclasses import asdict
from time import time
from uuid import uuid4

from sqlalchemy import select

from backend.app.models import Business, Document
from backend.app.services.document_reconciliation import reconcile_document_storage


def add_document(db, business, **changes):
    name = f"{uuid4().hex}.pdf"
    fields = dict(business_id=business.id, original_filename="private original.pdf",
                  stored_filename=name, file_type="pdf", file_size=9,
                  file_path=f"{business.id}/{name}")
    document = Document(**{**fields, **changes})
    db.add(document)
    db.flush()
    return document


def add_business(db):
    business = Business(business_name="Test", owner_name="Test", business_type="Test", monthly_revenue=0)
    db.add(business)
    db.flush()
    return business


def put(root, relative):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"synthetic")
    return path


def test_reconciliation_classifies_entries_without_mutating_files_or_rows(
    test_db_session_factory, tmp_path,
):
    root = tmp_path / "uploads"
    with test_db_session_factory.begin() as db:
        business = add_business(db)
        matched = add_document(db, business)
        missing = add_document(db, business)
        pending = add_document(db, business)
        invalid = add_document(db, business, file_path="../outside.pdf")
        stored = put(root, matched.file_path)
        orphan = put(root, f"{business.id}/{uuid4().hex}.png")
        staged = put(root, pending.file_path.replace("/", "/.deleting/", 1))
        detached = put(root, f"{business.id}/.deleting/{uuid4().hex}.jpg")
        old = put(root, "tmpabcd1234.tmp")
        os.utime(old, (time() - 7200, time() - 7200))
        fresh = put(root, "tmpabcd1235.tmp")
        extra = put(root, f"{business.id}/unexpected.txt")
        finding_ids = missing.id, pending.id, invalid.id

    with test_db_session_factory() as db:
        # The reconciliation query must not autoflush any caller changes.
        db.add(Business(business_name="Unflushed"))
        report = reconcile_document_storage(db, upload_directory=root)
        assert len(db.new) == 1
        db.rollback()
        assert len(db.scalars(select(Document)).all()) == 4
    assert {item.document_id for item in report.missing_files} == set(finding_ids[:2])
    assert [item.relative_path for item in report.orphaned_files] == [orphan.relative_to(root).as_posix()]
    assert [item.relative_path for item in report.abandoned_uploads] == [old.name]
    staged_by_reason = {item.reason: item for item in report.staged_deletions}
    assert staged_by_reason["metadata_present"].document_id == finding_ids[1]
    assert staged_by_reason["metadata_absent"].relative_path == detached.relative_to(root).as_posix()
    assert any(item.document_id == finding_ids[2] and item.relative_path is None for item in report.unsafe_paths)
    assert any(item.relative_path == extra.relative_to(root).as_posix() for item in report.unsafe_paths)
    assert "private original.pdf" not in str(asdict(report))
    assert "../outside.pdf" not in str(asdict(report))
    for path in [stored, orphan, staged, detached, old, fresh, extra]:
        assert path.read_bytes() == b"synthetic"


def make_directory_link(path, target):
    if os.name == "nt":
        from _winapi import CreateJunction

        CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


def test_reconciliation_does_not_follow_links_in_business_directory_or_root(
    test_db_session_factory, tmp_path,
):
    outside = tmp_path / "outside"
    root = tmp_path / "uploads"
    root.mkdir()
    with test_db_session_factory.begin() as db:
        business = add_business(db)
        document = add_document(db, business)
        outside_file = put(outside, document.stored_filename)
        make_directory_link(root / str(business.id), outside)
        doc_id = document.id

    with test_db_session_factory() as db:
        report = reconcile_document_storage(db, upload_directory=root)
        assert not report.orphaned_files and not report.missing_files
        assert any(item.document_id == doc_id for item in report.unsafe_paths)
        aliased = tmp_path / "linked_root"
        make_directory_link(aliased, outside)
        root_report = reconcile_document_storage(db, upload_directory=aliased)
        assert any(item.reason == "unsafe_upload_directory" for item in root_report.unsafe_paths)
        assert not root_report.orphaned_files and not root_report.missing_files
    assert outside_file.read_bytes() == b"synthetic"


def test_reconciliation_handles_an_absent_upload_root_without_creating_it(
    test_db_session_factory, tmp_path,
):
    root = tmp_path / "absent"
    with test_db_session_factory.begin() as db:
        doc = add_document(db, add_business(db))
        doc_id = doc.id
    with test_db_session_factory() as db:
        report = reconcile_document_storage(db, upload_directory=root)
    assert [item.document_id for item in report.missing_files] == [doc_id]
    assert not root.exists()
