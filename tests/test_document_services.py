from io import BytesIO
import sys
from uuid import UUID

import pytest

from backend.app.models import Document
from backend.app.services import document_storage
from backend.app.services.document_storage import (
    DocumentStorageError,
    delete_document,
    store_document,
)
from backend.app.services.document_validation import (
    MAX_DOCUMENT_BYTES,
    DocumentValidationError,
)


PDF = b"%PDF-1.7\nfixture"
JPEG = b"\xff\xd8\xff\xe0fixture"
PNG = b"\x89PNG\r\n\x1a\nfixture"
STORED_NAME = "0123456789abcdef0123456789abcdef.pdf"


@pytest.fixture
def uploads(tmp_path):
    return tmp_path / "uploads"


@pytest.mark.parametrize(
    ("filename", "file_type", "contents"),
    [
        ("Sales.PDF", "pdf", PDF),
        ("Scan.jpg", "jpg", JPEG),
        ("Scan.JPEG", "jpeg", JPEG),
        ("Receipt.png", "png", PNG),
    ],
)
def test_stores_supported_formats_with_document_model_metadata(
    uploads, filename, file_type, contents
):
    stream = BytesIO(contents)
    metadata = store_document(stream, f"  {filename}  ", 12, upload_directory=uploads)
    document = Document(**metadata)

    assert document.business_id == 12
    assert document.original_filename == filename
    assert document.file_type == file_type
    assert document.file_size == len(contents)
    assert document.file_path == f"12/{document.stored_filename}"
    assert document.stored_filename.endswith(f".{file_type}")
    assert UUID(document.stored_filename.split(".")[0]).version == 4
    assert (uploads / document.file_path).read_bytes() == contents
    assert list(uploads.iterdir()) == [uploads / "12"]
    assert not stream.closed


@pytest.mark.parametrize(
    ("filename", "contents", "message"),
    [
        ("report.exe", PDF, "extension must be"),
        ("report.pdf", b"", "empty"),
        ("report.jpg", b"not a jpeg", "does not match"),
        ("report.png", PNG[:7], "does not match"),
        ("report.pdf", PNG, "does not match"),
        ("report.jpeg", PDF, "does not match"),
    ],
)
def test_rejects_invalid_documents_without_creating_files(uploads, filename, contents, message):
    with pytest.raises(DocumentValidationError, match=message):
        store_document(BytesIO(contents), filename, 1, upload_directory=uploads)
    assert not uploads.exists()


@pytest.mark.parametrize(
    "filename",
    [
        "../report.pdf",
        r"..\report.pdf",
        "/report.pdf",
        r"C:\report.pdf",
        "report:stream.pdf",
        "bad?.pdf",
        "bad\x00.pdf",
        "bad\u202e.pdf",
        "NUL.pdf",
        "report.pdf.",
        ".pdf",
        " ",
        "a" * 252 + ".pdf",
    ],
)
def test_rejects_unsafe_original_filenames(uploads, filename):
    with pytest.raises(DocumentValidationError):
        store_document(BytesIO(PDF), filename, 1, upload_directory=uploads)
    assert not uploads.exists()


@pytest.mark.parametrize("business_id", [0, -1, True, "../outside"])
def test_rejects_invalid_business_paths(uploads, business_id):
    with pytest.raises(DocumentStorageError, match="positive integer"):
        store_document(BytesIO(PDF), "report.pdf", business_id, upload_directory=uploads)
    assert not uploads.exists()


class BoundedStream(BytesIO):
    def read(self, size=-1):
        assert 0 < size <= 64 * 1024
        return super().read(size)


def test_stores_document_at_exact_size_limit(uploads):
    stream = BoundedStream(PDF + b"a" * (MAX_DOCUMENT_BYTES - len(PDF)))
    metadata = store_document(stream, "report.pdf", 1, upload_directory=uploads)
    assert metadata["file_size"] == MAX_DOCUMENT_BYTES
    assert (uploads / metadata["file_path"]).stat().st_size == MAX_DOCUMENT_BYTES


def test_oversized_stream_is_rejected_and_partial_file_removed(uploads):
    stream = BoundedStream(PDF + b"a" * MAX_DOCUMENT_BYTES)
    with pytest.raises(DocumentValidationError, match="10 MiB"):
        store_document(stream, "report.pdf", 1, upload_directory=uploads)
    assert stream.tell() == MAX_DOCUMENT_BYTES + 1
    assert list(uploads.rglob("*")) == [uploads / "1"]


def test_short_stream_reads_preserve_the_signature_and_payload(uploads):
    class ShortReadStream(BytesIO):
        def read(self, size):
            return super().read(min(size, 2))

    metadata = store_document(ShortReadStream(PNG), "report.png", 1, upload_directory=uploads)
    assert (uploads / metadata["file_path"]).read_bytes() == PNG


def test_read_error_removes_partial_file(uploads):
    class FailingStream(BytesIO):
        def read(self, size):
            if self.tell() >= len(PDF):
                raise OSError("Stream interrupted")
            return super().read(size)

    with pytest.raises(OSError, match="Stream interrupted"):
        store_document(FailingStream(PDF), "report.pdf", 1, upload_directory=uploads)
    assert list(uploads.rglob("*")) == [uploads / "1"]


def test_storing_the_same_original_filename_creates_distinct_files(uploads):
    first = store_document(BytesIO(PDF), "report.pdf", 1, upload_directory=uploads)
    second = store_document(BytesIO(PDF), "report.pdf", 1, upload_directory=uploads)
    assert first["stored_filename"] != second["stored_filename"]
    assert len(list((uploads / "1").iterdir())) == 2


def test_publication_failure_cleans_up_and_does_not_overwrite(uploads, monkeypatch):
    monkeypatch.setattr(document_storage, "uuid4", lambda: UUID(STORED_NAME.split(".")[0]))
    metadata = store_document(BytesIO(PDF), "report.pdf", 1, upload_directory=uploads)
    with pytest.raises(FileExistsError):
        store_document(BytesIO(PDF + b"new"), "report.pdf", 1, upload_directory=uploads)
    stored_path = uploads / metadata["file_path"]
    assert stored_path.read_bytes() == PDF
    assert set(uploads.rglob("*")) == {uploads / "1", stored_path}


def test_safe_deletion_is_idempotent_and_scoped_to_the_stored_file(uploads):
    first = store_document(BytesIO(PDF), "report.pdf", 1, upload_directory=uploads)
    second = store_document(BytesIO(PDF), "report.pdf", 2, upload_directory=uploads)
    assert delete_document(first["file_path"], upload_directory=uploads) is True
    assert delete_document(first["file_path"], upload_directory=uploads) is False
    assert (uploads / second["file_path"]).read_bytes() == PDF


def test_deletion_rejects_paths_outside_uploads(uploads, tmp_path):
    outside = tmp_path / STORED_NAME
    outside.write_bytes(PDF)
    for path in [
        str(outside),
        f"../{STORED_NAME}",
        f"1/../../{STORED_NAME}",
        rf"1\..\..\{STORED_NAME}",
        f"C:/{STORED_NAME}",
    ]:
        with pytest.raises(DocumentStorageError, match="Invalid document storage path"):
            delete_document(path, upload_directory=uploads)
    assert outside.read_bytes() == PDF


def make_directory_link(path, target):
    if sys.platform == "win32":
        from _winapi import CreateJunction

        CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


def test_business_directory_link_cannot_redirect_storage_or_deletion(uploads, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / STORED_NAME
    outside_file.write_bytes(PDF)
    uploads.mkdir()
    make_directory_link(uploads / "1", outside)

    with pytest.raises(DocumentStorageError, match="Unsafe document storage"):
        store_document(BytesIO(PDF), "report.pdf", 1, upload_directory=uploads)
    with pytest.raises(DocumentStorageError, match="Unsafe document storage"):
        delete_document(f"1/{STORED_NAME}", upload_directory=uploads)
    assert list(outside.iterdir()) == [outside_file]
    assert outside_file.read_bytes() == PDF


def test_upload_root_cannot_be_created_through_a_directory_link(uploads, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    make_directory_link(uploads, outside)
    with pytest.raises(DocumentStorageError, match="Unsafe document storage"):
        store_document(BytesIO(PDF), "report.pdf", 1, upload_directory=uploads / "nested")
    assert list(outside.iterdir()) == []
