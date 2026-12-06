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
    DocumentValidationError,
    validate_filename,
    validate_signature,
)


DEFAULT_UPLOAD_DIRECTORY = Path(__file__).resolve().parents[2] / "uploads"
_CHUNK_BYTES = 64 * 1024
_STORAGE_PATH = re.compile(r"[1-9][0-9]*/[0-9a-f]{32}\.(?:pdf|jpg|jpeg|png)")


class DocumentStorageError(ValueError):
    """A storage path does not meet the service's containment rules."""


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
                    raise DocumentValidationError("Document exceeds the 10 MiB limit.")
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


def delete_document(
    file_path: str, *, upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY
) -> bool:
    """Delete a generated storage path. Return False if the file is absent."""
    if not _STORAGE_PATH.fullmatch(file_path):
        raise DocumentStorageError("Invalid document storage path.")

    root = _upload_root(upload_directory)
    target = root / file_path
    try:
        _check_directory(root)
        _check_directory(target.parent)
        _check_path_type(target, directory=False)
        target.unlink()
    except FileNotFoundError:
        return False
    return True
