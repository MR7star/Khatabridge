import re
import stat
from dataclasses import dataclass
from pathlib import Path
from time import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Document
from backend.app.services.document_storage import (
    DEFAULT_UPLOAD_DIRECTORY,
    DocumentStorageError,
    _check_path_type,
    is_document_storage_path,
    validate_document_reference,
)


_BUSINESS_DIRECTORY = re.compile(r"[1-9][0-9]*")
_TEMPORARY_FILE = re.compile(r"tmp[a-z0-9_]{8}\.tmp")


@dataclass(frozen=True)
class ReconciliationFinding:
    reason: str
    relative_path: str | None = None
    document_id: int | None = None


@dataclass(frozen=True)
class ReconciliationReport:
    missing_files: tuple[ReconciliationFinding, ...]
    orphaned_files: tuple[ReconciliationFinding, ...]
    abandoned_uploads: tuple[ReconciliationFinding, ...]
    staged_deletions: tuple[ReconciliationFinding, ...]
    unsafe_paths: tuple[ReconciliationFinding, ...]


def _read_references(db: Session):
    with db.no_autoflush:
        return db.execute(
            select(
                Document.id, Document.business_id, Document.stored_filename,
                Document.file_type, Document.file_path,
            ).order_by(Document.id)
        ).all()


def _entries(directory: Path):
    _check_path_type(directory, directory=True)
    for entry in sorted(directory.iterdir()):
        try:
            info = entry.lstat()
        except FileNotFoundError:
            # A concurrent upload or deletion can move an entry after listing.
            continue
        reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        yield entry, info, reparse


def reconcile_document_storage(
    db: Session,
    *,
    upload_directory: Path = DEFAULT_UPLOAD_DIRECTORY,
    temporary_minimum_age_seconds: float = 3600,
) -> ReconciliationReport:
    """Compare metadata and file names without opening file contents or writing.

    Run with uploads and deletions paused for a stable report. Temporary files
    older than the threshold are candidates for review.
    """
    if temporary_minimum_age_seconds < 0:
        raise ValueError("Temporary file age must be nonnegative.")
    cutoff = time() - temporary_minimum_age_seconds
    references = {}
    found = set()
    staged = set()
    orphans = []
    temporary = []
    unsafe = []
    blocked = set()

    for doc_id, business_id, filename, file_type, path in _read_references(db):
        try:
            validate_document_reference(path, business_id, filename, file_type)
        except DocumentStorageError:
            unsafe.append(ReconciliationFinding("invalid_database_reference", document_id=doc_id))
        else:
            references[path] = doc_id

    def flag(relative: str, reason: str = "unexpected_storage_entry"):
        blocked.add(relative)
        unsafe.append(ReconciliationFinding(reason, relative))

    def scan_business(directory: Path):
        for entry, info, reparse in _entries(directory):
            relative = f"{directory.name}/{entry.name}"
            if reparse or stat.S_ISLNK(info.st_mode):
                flag(relative, "linked_storage_entry")
            elif entry.name == ".deleting" and stat.S_ISDIR(info.st_mode):
                for pending, pending_info, pending_reparse in _entries(entry):
                    active = f"{directory.name}/{pending.name}"
                    if (
                        not pending_reparse and stat.S_ISREG(pending_info.st_mode)
                        and is_document_storage_path(active)
                    ):
                        staged.add(active)
                    else:
                        flag(f"{relative}/{pending.name}")
            elif stat.S_ISREG(info.st_mode) and is_document_storage_path(relative):
                found.add(relative)
                if relative not in references:
                    orphans.append(ReconciliationFinding("missing_database_reference", relative))
            else:
                flag(relative)

    try:
        root = upload_directory.absolute()
        if ".." in root.parts:
            raise DocumentStorageError("Unsafe upload directory.")
        # Check each component before accessing the next, without resolving links.
        for directory in (*reversed(root.parents), root):
            _check_path_type(directory, directory=True)
    except FileNotFoundError:
        pass
    except DocumentStorageError:
        flag(".", "unsafe_upload_directory")
    except OSError:
        raise DocumentStorageError("Unable to safely scan the upload directory.") from None
    else:
        try:
            for entry, info, reparse in _entries(root):
                if reparse or stat.S_ISLNK(info.st_mode):
                    flag(entry.name, "linked_storage_entry")
                elif stat.S_ISDIR(info.st_mode) and _BUSINESS_DIRECTORY.fullmatch(entry.name):
                    scan_business(entry)
                elif stat.S_ISREG(info.st_mode) and _TEMPORARY_FILE.fullmatch(entry.name):
                    if info.st_mtime <= cutoff:
                        temporary.append(ReconciliationFinding("old_temporary_upload", entry.name))
                else:
                    flag(entry.name)
        except (OSError, DocumentStorageError):
            raise DocumentStorageError("Unable to safely scan the upload directory.") from None

    missing = []
    for path, doc_id in references.items():
        if path in found:
            continue
        if blocked.intersection({".", path, path.split("/", 1)[0]}):
            unsafe.append(ReconciliationFinding("blocked_database_reference", path, doc_id))
        else:
            missing.append(ReconciliationFinding("missing_active_file", path, doc_id))

    return ReconciliationReport(
        missing_files=tuple(missing),
        orphaned_files=tuple(orphans),
        abandoned_uploads=tuple(temporary),
        staged_deletions=tuple(
            ReconciliationFinding(
                "metadata_present" if path in references else "metadata_absent",
                path.replace("/", "/.deleting/", 1),
                references.get(path),
            )
            for path in sorted(staged)
        ),
        unsafe_paths=tuple(unsafe),
    )
