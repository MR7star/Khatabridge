import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, TypedDict
from uuid import uuid4

from .document_validation import (
    MAX_DOCUMENT_BYTES,
    SIGNATURE_BYTES,
    DocumentTooLargeError,
    validate_filename,
    validate_signature,
)


DEFAULT_UPLOAD_DIRECTORY = Path(__file__).resolve().parents[2] / "uploads"
_CHUNK_BYTES = 64 * 1024
_STORAGE_PATH = re.compile(r"[1-9][0-9]*/[0-9a-f]{32}\.(?:pdf|jpg|jpeg|png)")
_DELETION_DIRECTORY = ".deleting"


class DocumentStorageError(ValueError):
    """A storage path does not meet the service's containment rules."""


class DocumentDeletionPendingError(DocumentStorageError):
    """The staged file is still awaiting deletion or recovery."""


class DocumentFileBusyError(DocumentStorageError):
    """The filesystem cannot move an open document right now."""


class StoredDocument(TypedDict):
    business_id: int
    original_filename: str
    stored_filename: str
    file_path: str
    file_type: str
    file_size: int


def _check_path_type(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    is_reparse_point = (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    if not expected_type(info.st_mode) or is_reparse_point:
        raise DocumentStorageError("Unsafe document storage path.")


def _check_directory(directory: Path) -> None:
    _check_path_type(directory, directory=True)
    if directory.resolve(strict=True) != directory:
        raise DocumentStorageError("Unsafe document storage directory.")


def _ensure_directory(directory: Path, *, parents: bool = False) -> None:
    try:
        directory.mkdir(mode=0o700, parents=parents)
    except FileExistsError:
        pass
    _check_directory(directory)


def _upload_root(upload_directory: Path) -> Path:
    root = upload_directory.absolute()
    if root.resolve() != root:
        raise DocumentStorageError("Unsafe document storage directory.")
    return root


def store_document(
    stream: BinaryIO,
    original_filename: str,
    business_id: int,
    *,
    upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY,
) -> StoredDocument:
    """Store a binary stream from its current position and return Document fields.

    The caller owns the input stream. Provision the upload directory so only the
    application account and trusted operators can modify it or its parents.
    """
    if type(business_id) is not int or business_id <= 0:
        raise DocumentStorageError("Business ID must be a positive integer.")
    filename, file_type = validate_filename(original_filename)
    header = bytearray()
    while len(header) < SIGNATURE_BYTES:
        part = stream.read(SIGNATURE_BYTES - len(header))
        if not part:
            break
        header.extend(part)
    validate_signature(file_type, bytes(header))

    root = _upload_root(upload_directory)
    _ensure_directory(root, parents=True)
    business_directory = root / str(business_id)
    _ensure_directory(business_directory)
    stored_filename = f"{uuid4().hex}.{file_type}"
    destination = business_directory / stored_filename

    file_size = len(header)
    temporary_path = None
    try:
        with NamedTemporaryFile(dir=root, suffix=".tmp", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(header)
            while chunk := stream.read(
                min(_CHUNK_BYTES, MAX_DOCUMENT_BYTES - file_size + 1)
            ):
                file_size += len(chunk)
                if file_size > MAX_DOCUMENT_BYTES:
                    raise DocumentTooLargeError("Document exceeds the 10 MiB limit.")
                temporary.write(chunk)

        _check_directory(root)
        _check_directory(business_directory)
        # Windows rename fails if the destination exists. POSIX rename would
        # replace it, so publish with a hard link before unlinking the temp file.
        if os.name == "nt":
            temporary_path.rename(destination)
        else:
            os.link(temporary_path, destination)
    finally:
        if temporary_path is not None:
            _check_directory(root)
            temporary_path.unlink(missing_ok=True)

    return {
        "business_id": business_id,
        "original_filename": filename,
        "stored_filename": stored_filename,
        "file_path": destination.relative_to(root).as_posix(),
        "file_type": file_type,
        "file_size": file_size,
    }


def _document_location(file_path: str, upload_directory: Path) -> Path:
    if not is_document_storage_path(file_path):
        raise DocumentStorageError("Invalid document storage path.")
    root = _upload_root(upload_directory)
    target = root / file_path
    _check_directory(root)
    _check_directory(target.parent)
    return target


def is_document_storage_path(file_path: str) -> bool:
    return _STORAGE_PATH.fullmatch(file_path) is not None


def validate_document_reference(
    file_path: str, business_id: int, stored_filename: str, file_type: str
) -> str:
    if (
        not is_document_storage_path(file_path)
        or file_path != f"{business_id}/{stored_filename}"
        or not stored_filename.endswith(f".{file_type}")
    ):
        raise DocumentStorageError("Invalid document storage metadata.")
    return file_path


def _staged_location(target: Path, *, create: bool = False) -> Path:
    staging = target.parent / _DELETION_DIRECTORY
    if create:
        _ensure_directory(staging)
    else:
        _check_directory(staging)
    return staging / target.name


def open_document(
    file_path: str,
    *,
    upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY,
    expected_size: int | None = None,
) -> BinaryIO:
    """Open a regular upload for streaming. The caller must close the file."""
    target = _document_location(file_path, upload_directory)
    _check_path_type(target, directory=False)
    descriptor = os.open(
        target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    )
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise DocumentStorageError("Unsafe document storage path.")
        if expected_size is not None and info.st_size != expected_size:
            raise DocumentStorageError("Stored document size does not match its metadata.")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def _require_no_staged_file(target: Path) -> None:
    try:
        _check_path_type(_staged_location(target), directory=False)
    except FileNotFoundError:
        return
    raise DocumentDeletionPendingError("Document deletion is pending.")


def stage_document_deletion(
    file_path: str, *, upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY
) -> bool:
    """Move an upload aside before deleting its row, preserving it for rollback."""
    try:
        target = _document_location(file_path, upload_directory)
    except FileNotFoundError:
        return False

    _require_no_staged_file(target)
    try:
        _check_path_type(target, directory=False)
        target.rename(_staged_location(target, create=True))
    except FileNotFoundError:
        # Another caller may have moved the file between the check and rename.
        _require_no_staged_file(target)
        return False
    except OSError as exc:
        if getattr(exc, "winerror", None) in {32, 33}:
            raise DocumentFileBusyError("Document file is busy.") from None
        raise
    return True


def restore_staged_document(
    file_path: str, *, upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY
) -> None:
    target = _document_location(file_path, upload_directory)
    staged = _staged_location(target)
    _check_path_type(staged, directory=False)
    try:
        target.lstat()
    except FileNotFoundError:
        staged.rename(target)
    else:
        raise DocumentStorageError("Document cannot be restored over an existing path.")


def delete_document(
    file_path: str, *, upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY, staged: bool = False
) -> bool:
    """Delete a regular upload or its staged copy. Return False if absent."""
    try:
        target = _document_location(file_path, upload_directory)
        if staged:
            target = _staged_location(target)
        _check_path_type(target, directory=False)
        target.unlink()
    except FileNotFoundError:
        return False
    return True
