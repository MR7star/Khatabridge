import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
from pathlib import Path
from typing import BinaryIO, Self

from backend.app.services import document_storage
from backend.app.services.document_validation import (
    MAX_DOCUMENT_BYTES,
    SIGNATURE_BYTES,
    DocumentValidationError,
    validate_signature,
)

from .exceptions import (
    EmptyExtractionResultError,
    InvalidDocumentError,
    UnsupportedDocumentFormatError,
)


class DocumentFormat(StrEnum):
    PDF = "pdf"
    JPEG = "jpeg"
    PNG = "png"

    @classmethod
    def parse(cls, value: str) -> Self:
        if isinstance(value, str):
            normalized = value.lower()
            if normalized == "jpg":
                normalized = "jpeg"
            try:
                return cls(normalized)
            except ValueError:
                pass
        raise UnsupportedDocumentFormatError()


class ExtractionMethod(StrEnum):
    NATIVE_TEXT = "native_text"
    OCR = "ocr"
    VISION = "vision"
    MIXED = "mixed"


class ExtractionWarning(StrEnum):
    BLANK_PAGE = "blank_page"
    NO_EXTRACTABLE_TEXT = "no_extractable_text"
    PARSER_WARNING = "parser_warning"
    PARTIAL_TEXT = "partial_text"
    LOW_CONFIDENCE = "low_confidence"


def validate_engine_name(name: str) -> None:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name):
        raise ValueError("Engine name must be a lowercase identifier of up to 64 characters.")


def _validate_confidence(value: float | None) -> None:
    if value is not None and (type(value) not in (int, float) or not 0 <= value <= 1):
        raise ValueError("Confidence must be a number from zero to one or None.")


def _validate_warnings(warnings: tuple[ExtractionWarning, ...]) -> None:
    if not isinstance(warnings, tuple) or any(
        not isinstance(warning, ExtractionWarning) for warning in warnings
    ):
        raise ValueError("Warnings must be a tuple of extraction warning codes.")


@dataclass(frozen=True, slots=True)
class ExtractionInput:
    """Borrowed, validated binary input positioned at the start of the document."""

    file_format: DocumentFormat
    file_size: int
    stream: BinaryIO = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.file_format, DocumentFormat):
            raise UnsupportedDocumentFormatError()
        if type(self.file_size) is not int or not 0 < self.file_size <= MAX_DOCUMENT_BYTES:
            raise InvalidDocumentError()
        try:
            valid_stream = (
                self.stream.readable()
                and self.stream.seekable()
                and self.stream.tell() == 0
                and self.stream.read(0) == b""
            )
        except (AttributeError, OSError, TypeError, ValueError):
            raise InvalidDocumentError() from None
        if not valid_stream:
            raise InvalidDocumentError()

    @classmethod
    @contextmanager
    def from_storage(
        cls,
        *,
        business_id: int,
        stored_filename: str,
        file_path: str,
        file_type: str,
        file_size: int,
        upload_directory: Path = document_storage.DEFAULT_UPLOAD_DIRECTORY,
    ) -> Iterator[Self]:
        """Open a persisted reference using the existing private storage checks."""
        file_format = DocumentFormat.parse(file_type)
        if type(file_size) is not int or not 0 < file_size <= MAX_DOCUMENT_BYTES:
            raise InvalidDocumentError()
        try:
            reference = document_storage.validate_document_reference(
                file_path, business_id, stored_filename, file_type
            )
            stream = document_storage.open_document(
                reference, upload_directory=upload_directory, expected_size=file_size
            )
        except (OSError, document_storage.DocumentStorageError):
            raise InvalidDocumentError() from None

        with stream:
            try:
                validate_signature(file_format.value, stream.read(SIGNATURE_BYTES))
                stream.seek(0)
            except (OSError, DocumentValidationError):
                raise InvalidDocumentError() from None
            yield cls(file_format=file_format, file_size=file_size, stream=stream)


@dataclass(frozen=True, slots=True)
class PageExtractionResult:
    page_number: int
    method: ExtractionMethod
    text: str = field(repr=False)
    confidence: float | None = None
    warnings: tuple[ExtractionWarning, ...] = ()

    def __post_init__(self) -> None:
        if type(self.page_number) is not int or self.page_number < 1:
            raise ValueError("Page number must be a positive integer.")
        if not isinstance(self.method, ExtractionMethod):
            raise ValueError("Page method must be an extraction method.")
        if not isinstance(self.text, str):
            raise ValueError("Page text must be a string.")
        _validate_confidence(self.confidence)
        _validate_warnings(self.warnings)


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    engine_name: str
    pages: tuple[PageExtractionResult, ...] = field(repr=False)
    duration_seconds: float
    confidence: float | None = None
    warnings: tuple[ExtractionWarning, ...] = ()

    def __post_init__(self) -> None:
        validate_engine_name(self.engine_name)
        duration = self.duration_seconds
        if type(duration) not in (int, float) or duration < 0 or (
            isinstance(duration, float) and not isfinite(duration)
        ):
            raise ValueError("Duration must be finite and nonnegative.")
        _validate_confidence(self.confidence)
        _validate_warnings(self.warnings)
        if not isinstance(self.pages, tuple) or any(
            not isinstance(page, PageExtractionResult) or page.page_number != index
            for index, page in enumerate(self.pages, start=1)
        ):
            raise ValueError("Pages must be a tuple of contiguous, one-based page results.")
        if not any(page.text.strip() for page in self.pages):
            raise EmptyExtractionResultError()

    @property
    def text(self) -> str:
        """Join the page text in source order."""
        return "\n\n".join(page.text for page in self.pages)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def method(self) -> ExtractionMethod:
        first = self.pages[0].method
        if all(page.method == first for page in self.pages):
            return first
        return ExtractionMethod.MIXED
