from dataclasses import dataclass, replace
from io import BytesIO, StringIO

import pytest

from backend.app.services.document_storage import store_document
from backend.app.services.document_validation import MAX_DOCUMENT_BYTES
from backend.app.services.extraction import (
    DocumentFormat,
    ExtractionConfiguration,
    ExtractionEngine,
    ExtractionEngineRegistry,
    ExtractionError,
    ExtractionInput,
    ExtractionMethod,
    ExtractionResult,
    ExtractionWarning,
    PageExtractionResult,
)
from backend.app.services.extraction.exceptions import (
    EmptyExtractionResultError,
    EngineUnavailableError,
    ExtractionTimeoutError,
    InvalidDocumentError,
    ResourceLimitExceededError,
    UnexpectedExtractionError,
    UnsupportedDocumentFormatError,
)


PDF = b"%PDF-1.7\nsynthetic input"
JPEG = b"\xff\xd8\xffsynthetic input"
SENSITIVE_TEXT = "Synthetic ledger reference 76598"
DEFAULTS = ExtractionConfiguration()


@dataclass
class SyntheticEngine:
    name: str
    supported_formats: frozenset[DocumentFormat] = frozenset({DocumentFormat.PDF})
    available: bool = True
    fail: bool = False

    def is_available(self, configuration: ExtractionConfiguration) -> bool:
        return self.available and configuration.ocr_language == "eng"

    def extract(
        self, document: ExtractionInput, configuration: ExtractionConfiguration
    ) -> ExtractionResult:
        if self.fail:
            raise ExtractionTimeoutError()
        assert document.stream.read(5) == b"%PDF-"
        assert configuration.max_pdf_pages == 50
        return ExtractionResult(
            self.name,
            (PageExtractionResult(1, ExtractionMethod.NATIVE_TEXT, SENSITIVE_TEXT),),
            duration_seconds=0.01,
        )


def private_input(metadata, root):
    return ExtractionInput.from_storage(
        business_id=metadata["business_id"],
        stored_filename=metadata["stored_filename"],
        file_path=metadata["file_path"],
        file_type=metadata["file_type"],
        file_size=metadata["file_size"],
        upload_directory=root,
    )


def test_synthetic_engine_reads_checked_private_stream_and_returns_typed_result(tmp_path):
    root = tmp_path / "uploads"
    metadata = store_document(BytesIO(PDF), "test.pdf", 7, upload_directory=root)
    registry = ExtractionEngineRegistry()
    engine: ExtractionEngine = SyntheticEngine("synthetic_pdf")
    registry.register(engine)

    with private_input(metadata, root) as document:
        assert document.file_format is DocumentFormat.PDF
        assert document.file_size == len(PDF)
        assert str(root) not in repr(document)
        assert metadata["stored_filename"] not in repr(document)
        assert registry.select(document.file_format, DEFAULTS) is engine
        result = engine.extract(document, DEFAULTS)
        assert not document.stream.closed

    assert document.stream.closed
    assert result.engine_name == "synthetic_pdf"
    assert result.text == SENSITIVE_TEXT
    assert result.page_count == 1
    assert result.method is ExtractionMethod.NATIVE_TEXT
    assert result.confidence is None and result.pages[0].confidence is None
    assert SENSITIVE_TEXT not in repr(result)
    assert SENSITIVE_TEXT not in repr(result.pages[0])


def test_synthetic_engine_failure_preserves_safe_error_and_closes_input(tmp_path):
    metadata = store_document(BytesIO(PDF), "test.pdf", 7, upload_directory=tmp_path)
    registry = ExtractionEngineRegistry()
    registry.register(SyntheticEngine("synthetic", fail=True))
    with pytest.raises(ExtractionTimeoutError) as error:
        with private_input(metadata, tmp_path) as document:
            registry.select(document.file_format, DEFAULTS).extract(document, DEFAULTS)
    assert document.stream.closed
    assert error.value.code == "extraction_timeout"
    assert str(tmp_path) not in repr(error.value)


@pytest.mark.parametrize("suffix", ["jpg", "jpeg"])
def test_private_jpeg_suffixes_map_to_one_engine_format(tmp_path, suffix):
    metadata = store_document(BytesIO(JPEG), f"scan.{suffix}", 7, upload_directory=tmp_path)
    with private_input(metadata, tmp_path) as document:
        assert document.file_format is DocumentFormat.JPEG
        assert document.stream.read() == JPEG


@pytest.mark.parametrize("change", ["traversal", "wrong_business", "missing", "size", "signature"])
def test_private_input_rejects_invalid_storage_without_disclosing_paths(tmp_path, change):
    metadata = store_document(BytesIO(PDF), "test.pdf", 7, upload_directory=tmp_path)
    path = tmp_path / metadata["file_path"]
    if change == "traversal":
        metadata["file_path"] = "../outside.pdf"
    elif change == "wrong_business":
        metadata["business_id"] = 8
    elif change == "missing":
        path.unlink()
    elif change == "size":
        path.write_bytes(PDF[:-1])
    else:
        path.write_bytes(b"!" + PDF[1:])

    with pytest.raises(InvalidDocumentError) as error:
        with private_input(metadata, tmp_path):
            pytest.fail("Invalid storage was opened for extraction")
    diagnostic = repr(error.value)
    assert str(tmp_path) not in diagnostic
    assert metadata["file_path"] not in diagnostic
    assert error.value.__suppress_context__


@pytest.mark.parametrize("size", [0, -1, True, MAX_DOCUMENT_BYTES + 1])
def test_input_validates_file_size(size):
    with pytest.raises(InvalidDocumentError):
        ExtractionInput(DocumentFormat.PDF, size, BytesIO(PDF))


def test_input_rejects_text_closed_and_mispositioned_streams():
    closed = BytesIO(PDF)
    closed.close()
    mispositioned = BytesIO(PDF)
    mispositioned.seek(2)
    for stream in (StringIO("text"), closed, mispositioned):
        with pytest.raises(InvalidDocumentError):
            ExtractionInput(DocumentFormat.PDF, len(PDF), stream)
    with pytest.raises(UnsupportedDocumentFormatError):
        ExtractionInput("tiff", len(PDF), BytesIO(PDF))


def test_result_preserves_page_methods_order_warnings_and_optional_confidence():
    native = PageExtractionResult(1, ExtractionMethod.NATIVE_TEXT, "Printed heading")
    scanned = PageExtractionResult(2, ExtractionMethod.OCR, "Scanned text", confidence=0.8)
    blank = PageExtractionResult(3, ExtractionMethod.OCR, "", warnings=(ExtractionWarning.BLANK_PAGE,))
    result = ExtractionResult(
        "synthetic", (native, scanned, blank), duration_seconds=0.42,
        warnings=(ExtractionWarning.PARTIAL_TEXT,),
    )
    assert result.page_count == 3
    assert result.method is ExtractionMethod.MIXED
    assert result.text == "Printed heading\n\nScanned text\n\n"
    assert result.confidence is None
    assert [page.confidence for page in result.pages] == [None, 0.8, None]
    assert result.warnings == (ExtractionWarning.PARTIAL_TEXT,)
    assert result.pages[2].warnings == (ExtractionWarning.BLANK_PAGE,)


@pytest.mark.parametrize("confidence", [None, 0, 1])
def test_confidence_accepts_missing_and_inclusive_bounds(confidence):
    page = PageExtractionResult(1, ExtractionMethod.VISION, "Test text", confidence=confidence)
    result = ExtractionResult("synthetic", (page,), 0, confidence=confidence)
    assert page.confidence == result.confidence == confidence


@pytest.mark.parametrize("confidence", [True, -0.1, 1.1, "0.5", float("nan"), float("inf")])
def test_invalid_confidence_rejected_for_page_and_document(confidence):
    page = PageExtractionResult(1, ExtractionMethod.OCR, "Test text")
    with pytest.raises(ValueError, match="Confidence"):
        replace(page, confidence=confidence)
    with pytest.raises(ValueError, match="Confidence"):
        ExtractionResult("synthetic", (page,), 0.1, confidence=confidence)


@pytest.mark.parametrize("duration", [True, -1, "1", float("inf"), float("nan")])
def test_result_rejects_invalid_processing_duration(duration):
    page = PageExtractionResult(1, ExtractionMethod.OCR, "Test text")
    with pytest.raises(ValueError, match="Duration"):
        ExtractionResult("synthetic", (page,), duration_seconds=duration)


def test_invalid_result_structure_fails_without_echoing_values():
    page = PageExtractionResult(1, ExtractionMethod.OCR, "Test text")
    for updates in ({"page_number": 0}, {"method": "ocr"}, {"text": 10}, {"warnings": (SENSITIVE_TEXT,)}):
        with pytest.raises(ValueError) as error:
            replace(page, **updates)
        assert SENSITIVE_TEXT not in str(error.value)
    with pytest.raises(ValueError, match="contiguous"):
        ExtractionResult("synthetic", (page, replace(page, page_number=3)), 0.2)
    with pytest.raises(ValueError, match="Engine name"):
        ExtractionResult(SENSITIVE_TEXT, (page,), 0.2)
    with pytest.raises(EmptyExtractionResultError):
        ExtractionResult("synthetic", (replace(page, text=" \n"),), 0.2)
    with pytest.raises(EmptyExtractionResultError):
        ExtractionResult("synthetic", (), 0.2)


def test_engine_registration_and_deterministic_selection():
    registry = ExtractionEngineRegistry()
    registry.register(SyntheticEngine("a_earliest"), priority=1)
    registry.register(SyntheticEngine("z_engine"), priority=5)
    preferred = SyntheticEngine("a_engine")
    registry.register(preferred, priority=5)
    registry.register(SyntheticEngine("unavailable", available=False), priority=100)
    jpeg = SyntheticEngine("image_engine", frozenset({DocumentFormat.PNG, DocumentFormat.JPEG}))
    registry.register(jpeg)
    assert registry.supported_formats() == frozenset(DocumentFormat)
    assert registry.select("PDF", DEFAULTS) is preferred
    assert registry.select("jpg", DEFAULTS) is jpeg
    assert registry.select("pdf", DEFAULTS, engine_name="z_engine").name == "z_engine"
    with pytest.raises(EngineUnavailableError):
        registry.select("pdf", DEFAULTS, engine_name="unavailable")
    with pytest.raises(ValueError, match="already registered"):
        registry.register(SyntheticEngine("a_engine"))
    with pytest.raises(ValueError, match="supported document formats"):
        registry.register(SyntheticEngine("invalid", frozenset()))
    with pytest.raises(ValueError, match="priority"):
        registry.register(SyntheticEngine("invalid"), priority=True)


def test_registry_distinguishes_unavailable_engines_from_unsupported_formats():
    registry = ExtractionEngineRegistry()
    registry.register(SyntheticEngine("pdf_only"))
    with pytest.raises(UnsupportedDocumentFormatError):
        registry.select("tiff", DEFAULTS)
    with pytest.raises(UnsupportedDocumentFormatError):
        registry.select("png", DEFAULTS, engine_name="pdf_only")
    with pytest.raises(EngineUnavailableError):
        registry.select("pdf", DEFAULTS, engine_name="unknown")
    with pytest.raises(EngineUnavailableError):
        registry.select("pdf", replace(DEFAULTS, ocr_language="hin"))


def test_registry_hides_unexpected_probe_details(monkeypatch):
    def broken_probe(self, configuration):
        raise RuntimeError(SENSITIVE_TEXT)

    monkeypatch.setattr(SyntheticEngine, "is_available", broken_probe)
    registry = ExtractionEngineRegistry()
    registry.register(SyntheticEngine("probe"))
    with pytest.raises(UnexpectedExtractionError) as error:
        registry.select("pdf", DEFAULTS)
    assert SENSITIVE_TEXT not in repr(error.value)
    assert error.value.__suppress_context__


def test_configuration_preserves_the_proposed_defaults_and_accepts_overrides():
    assert DEFAULTS == ExtractionConfiguration(50, 10_000, 10_000, 25_000_000, 500_000, 120, 200, "eng", 2)
    assert replace(DEFAULTS, max_pdf_pages=30, pdf_render_dpi=300, ocr_language="tam").ocr_language == "tam"


@pytest.mark.parametrize(("setting", "value"), [
    ("max_pdf_pages", 0), ("max_pdf_pages", 501), ("max_image_width", -1),
    ("max_image_height", 20_001), ("max_image_pixels", 100_000_001),
    ("max_text_characters", True), ("max_duration_seconds", 601),
    ("pdf_render_dpi", 71), ("pdf_render_dpi", 601), ("max_concurrent_jobs", 2.0),
    ("max_concurrent_jobs", 17), ("ocr_language", "English"), ("ocr_language", None),
])
def test_configuration_rejects_invalid_limits_and_language(setting, value):
    with pytest.raises(ValueError, match=setting):
        replace(DEFAULTS, **{setting: value})


@pytest.mark.parametrize(("error_type", "code"), [
    (UnsupportedDocumentFormatError, "unsupported_format"),
    (EngineUnavailableError, "engine_unavailable"),
    (InvalidDocumentError, "invalid_document"),
    (ExtractionTimeoutError, "extraction_timeout"),
    (ResourceLimitExceededError, "resource_limit_exceeded"),
    (EmptyExtractionResultError, "empty_result"),
    (UnexpectedExtractionError, "unexpected_failure"),
])
def test_extraction_errors_have_stable_codes_and_content_free_messages(error_type, code):
    error = error_type()
    assert isinstance(error, ExtractionError)
    assert error.code == code
    assert str(error) == error.message
    with pytest.raises(TypeError):
        error_type(SENSITIVE_TEXT)
