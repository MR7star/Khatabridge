import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
from threading import Barrier

import pypdf
import pytest
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from backend.app.services.document_storage import store_document
from backend.app.services.extraction import (
    DocumentFormat,
    ExtractionConfiguration,
    ExtractionEngine,
    ExtractionInput,
    ExtractionMethod,
    ExtractionWarning,
    NativePDFExtractor,
    create_default_registry,
    pdf_extractor,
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


CONFIG = ExtractionConfiguration()
IMAGE_ONLY = object()
FICTIONAL_LINES = [
    "Café Ledger – Test Shop",
    "Sale €12.50",
    "Sale €12.50",
    "Total €25.00",
]
PRIVATE_DIAGNOSTIC = "C:/private/test-ledger.pdf – fictional account 61042"


def make_pdf(*pages, password=None, compress=False):
    """Generate actual synthetic PDFs in memory, including a one-pixel image."""
    writer = pypdf.PdfWriter()
    for content in pages:
        page = writer.add_blank_page(width=612, height=792)
        if content is None:
            continue
        stream = DecodedStreamObject()
        if content is IMAGE_ONLY:
            image = DecodedStreamObject()
            image.update(DictionaryObject({
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(1),
                NameObject("/Height"): NumberObject(1),
                NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                NameObject("/BitsPerComponent"): NumberObject(8),
            }))
            image.set_data(b"\x80")
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/XObject"): DictionaryObject({
                    NameObject("/Im0"): writer._add_object(image),
                }),
            })
            stream.set_data(b"q 144 0 0 144 36 550 cm /Im0 Do Q\n")
        else:
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            lines = [f"<{line.encode('cp1252').hex()}> Tj" for line in content]
            operators = "BT /F1 12 Tf 36 720 Td\n" + "\n0 -18 Td\n".join(lines) + "\nET\n"
            stream.set_data(operators.encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream.flate_encode() if compress else stream)
    if password is not None:
        # A legacy algorithm keeps this rejection fixture free of crypto extras.
        writer.encrypt(password, algorithm="RC4-128")
    with BytesIO() as output:
        writer.write(output)
        return output.getvalue()


def extract(contents, configuration=CONFIG):
    with BytesIO(contents) as stream:
        document = ExtractionInput(DocumentFormat.PDF, len(contents), stream)
        return NativePDFExtractor().extract(document, configuration)


def stored_input(metadata, root):
    return ExtractionInput.from_storage(
        business_id=metadata["business_id"],
        stored_filename=metadata["stored_filename"],
        file_path=metadata["file_path"],
        file_type=metadata["file_type"],
        file_size=metadata["file_size"],
        upload_directory=root,
    )


def test_extracts_synthetic_financial_pdf_from_private_storage(tmp_path, caplog):
    with BytesIO(make_pdf(FICTIONAL_LINES)) as stream:
        metadata = store_document(stream, "fixture.pdf", 7, upload_directory=tmp_path)

    with stored_input(metadata, tmp_path) as document:
        engine: ExtractionEngine = create_default_registry().select("pdf", CONFIG)
        result = engine.extract(document, CONFIG)
        assert not document.stream.closed

    assert document.stream.closed
    assert result.text == "\n".join(FICTIONAL_LINES)
    assert result.engine_name == "pypdf_native"
    assert result.method is ExtractionMethod.NATIVE_TEXT
    assert result.page_count == 1
    assert result.duration_seconds >= 0
    assert result.confidence is None
    assert result.warnings == ()
    assert result.pages[0].page_number == 1
    assert result.pages[0].confidence is None
    assert result.pages[0].warnings == ()
    assert "Café Ledger" not in repr(result) + repr(result.pages[0]) + caplog.text
    assert str(tmp_path) not in repr(document) + caplog.text


def test_preserves_page_order_and_page_separator():
    result = extract(make_pdf(["First page", "One entry"], ["Second page"], ["Third page"]))
    assert [page.page_number for page in result.pages] == [1, 2, 3]
    assert [page.text for page in result.pages] == ["First page\nOne entry", "Second page", "Third page"]
    assert result.text == "First page\nOne entry\n\nSecond page\n\nThird page"
    assert result.warnings == ()


@pytest.mark.parametrize("non_text_page", [None, IMAGE_ONLY], ids=["blank", "image-only"])
def test_mixed_pdf_marks_pages_without_text_and_preserves_numbering(non_text_page):
    result = extract(make_pdf(["First entry"], non_text_page, ["Last entry"]))
    assert result.page_count == 3
    assert [page.page_number for page in result.pages] == [1, 2, 3]
    assert [page.text for page in result.pages] == ["First entry", "", "Last entry"]
    assert result.pages[1].warnings == (ExtractionWarning.NO_EXTRACTABLE_TEXT,)
    assert result.pages[0].warnings == result.pages[2].warnings == ()
    assert result.warnings == (ExtractionWarning.PARTIAL_TEXT,)
    assert result.method is ExtractionMethod.NATIVE_TEXT


@pytest.mark.parametrize("pages", [(), (None,), (IMAGE_ONLY,), (["   "],)],
                         ids=["zero-pages", "blank", "image-only", "whitespace"])
def test_entire_pdf_without_usable_text_reports_empty_result(pages):
    with pytest.raises(EmptyExtractionResultError):
        extract(make_pdf(*pages))


@pytest.mark.parametrize("case", ["invalid", "truncated", "password", "blank-password"])
def test_bad_or_encrypted_pdf_reports_a_safe_failure(case):
    if case == "invalid":
        contents = b"%PDF-1.7\nfictional malformed document\n"
    elif case == "truncated":
        contents = make_pdf(["Entry"]).split(b"startxref")[0]
    else:
        password = "synthetic fixture password" if case == "password" else ""
        contents = make_pdf(["Restricted entry"], password=password)
    with pytest.raises(InvalidDocumentError) as error:
        extract(contents)
    assert error.value.__context__ is None
    assert "Restricted entry" not in repr(error.value)


def test_page_boundary_and_rejection_before_text_parsing(monkeypatch):
    contents = make_pdf(["First"], ["Second"])
    assert extract(contents, replace(CONFIG, max_pdf_pages=2)).page_count == 2

    def unexpected_text_call(*_args, **_kwargs):
        pytest.fail("Text extraction started before checking page count")

    monkeypatch.setattr(pypdf.PageObject, "extract_text", unexpected_text_call)
    with pytest.raises(ResourceLimitExceededError):
        extract(contents, replace(CONFIG, max_pdf_pages=1))


@pytest.mark.parametrize(("pages", "expected"), [
    ((["€12.50"],), "€12.50"),
    ((["Debit"], ["Credit"]), "Debit\n\nCredit"),
])
def test_character_limit_exact_boundary_and_overflow(pages, expected):
    contents = make_pdf(*pages)
    assert extract(contents, replace(CONFIG, max_text_characters=len(expected))).text == expected
    with pytest.raises(ResourceLimitExceededError):
        extract(contents, replace(CONFIG, max_text_characters=len(expected) - 1))


def test_pypdf_enforces_scoped_decoded_stream_budget(monkeypatch):
    text = "Fictional ledger entry " * 20
    contents = make_pdf([text], compress=True)
    assert extract(contents).text == text
    monkeypatch.setattr(pdf_extractor, "_MAX_DECODED_STREAM_BYTES", 128)
    with pytest.raises(ResourceLimitExceededError):
        extract(contents)


def test_cooperative_deadline_stops_after_a_slow_page(monkeypatch):
    clock = 20
    seen = []
    original = pypdf.PageObject.extract_text

    def slow_extract(page, *args, **kwargs):
        nonlocal clock
        seen.append(page)
        result = original(page, *args, **kwargs)
        clock += 1
        return result

    monkeypatch.setattr(pdf_extractor, "monotonic", lambda: clock)
    monkeypatch.setattr(pypdf.PageObject, "extract_text", slow_extract)
    with pytest.raises(ExtractionTimeoutError):
        extract(make_pdf(["First"], ["Second"]), replace(CONFIG, max_duration_seconds=1))
    assert len(seen) == 1


def test_parser_resource_error_is_sanitized_and_no_later_page_is_read(monkeypatch, caplog):
    seen = []

    def logged_failure(page):
        seen.append(page)
        logging.getLogger("pypdf._page").warning(
            "Internal parser error %(exception)s", {"exception": pypdf.errors.LimitReachedError(PRIVATE_DIAGNOSTIC)}
        )
        return "Incomplete native text"

    monkeypatch.setattr(pypdf.PageObject, "extract_text", logged_failure)
    with pytest.raises(ResourceLimitExceededError) as error:
        extract(make_pdf(["First"], ["Second"]))
    assert len(seen) == 1
    assert PRIVATE_DIAGNOSTIC not in repr(error.value) + caplog.text


def test_parser_diagnostic_becomes_a_fixed_warning_without_logging_source_values(monkeypatch, caplog):
    original = pypdf.PageObject.extract_text

    def warn(page):
        logging.getLogger("pypdf._page").warning("Source diagnostic: %s", PRIVATE_DIAGNOSTIC)
        return original(page)

    monkeypatch.setattr(pypdf.PageObject, "extract_text", warn)
    result = extract(make_pdf(["Readable entry"]))
    assert result.warnings == (ExtractionWarning.PARTIAL_TEXT, ExtractionWarning.PARSER_WARNING)
    assert result.pages[0].warnings == (ExtractionWarning.PARSER_WARNING,)
    assert PRIVATE_DIAGNOSTIC not in caplog.text + repr(result)


def test_overlapping_extractions_isolate_warnings_and_restore_logging(monkeypatch, caplog):
    original = pypdf.PageObject.extract_text
    previous_factory = logging.getLogRecordFactory()
    previous_level = logging.getLogger("pypdf").level
    overlap = Barrier(2, timeout=5)

    def warn_one_page(page):
        text = original(page)
        overlap.wait()
        if text == "Page with warning":
            logging.getLogger("pypdf._page").warning("Parser values: %s", PRIVATE_DIAGNOSTIC)
        return text

    monkeypatch.setattr(pypdf.PageObject, "extract_text", warn_one_page)
    first_pdf = make_pdf(["Page with warning"])
    second_pdf = make_pdf(["Quiet page"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(extract, first_pdf)
        second = pool.submit(extract, second_pdf)
        assert ExtractionWarning.PARSER_WARNING in first.result(timeout=10).warnings
        assert second.result(timeout=10).warnings == ()
    assert PRIVATE_DIAGNOSTIC not in caplog.text
    assert logging.getLogRecordFactory() is previous_factory
    assert logging.getLogger("pypdf").level == previous_level


def test_reader_releases_resources_on_success_and_unexpected_failure(monkeypatch, tmp_path):
    contents = make_pdf(["Fictional entry"])
    metadata = store_document(BytesIO(contents), "fixture.pdf", 7, upload_directory=tmp_path)
    closed = []

    class TrackedReader(pypdf.PdfReader):
        def close(self):
            closed.append(True)
            super().close()

    monkeypatch.setattr(pypdf, "PdfReader", TrackedReader)
    with stored_input(metadata, tmp_path) as document:
        assert NativePDFExtractor().extract(document, CONFIG).text == "Fictional entry"
    assert document.stream.closed

    def fail(_page):
        raise RuntimeError(PRIVATE_DIAGNOSTIC)

    monkeypatch.setattr(pypdf.PageObject, "extract_text", fail)
    with pytest.raises(UnexpectedExtractionError) as error:
        with stored_input(metadata, tmp_path) as document:
            NativePDFExtractor().extract(document, CONFIG)
    assert document.stream.closed
    assert closed == [True, True]
    assert PRIVATE_DIAGNOSTIC not in repr(error.value)
    assert error.value.__context__ is None


def test_invalid_private_reference_fails_without_invoking_the_parser(tmp_path, monkeypatch):
    metadata = store_document(BytesIO(make_pdf(["Fixture"])), "fixture.pdf", 7, upload_directory=tmp_path)
    metadata["file_path"] = "../outside.pdf"

    def parser_must_not_run(*_args, **_kwargs):
        pytest.fail("Parser received an unchecked private path")

    monkeypatch.setattr(pypdf, "PdfReader", parser_must_not_run)
    with pytest.raises(InvalidDocumentError) as error:
        with stored_input(metadata, tmp_path) as document:
            NativePDFExtractor().extract(document, CONFIG)
    assert "outside.pdf" not in repr(error.value)


def test_registry_selects_the_native_engine_and_rejects_images():
    registry = create_default_registry()
    engine = registry.select("pdf", CONFIG)
    assert engine.name == "pypdf_native"
    assert engine is registry.select("pdf", CONFIG, engine_name="pypdf_native")
    assert registry.supported_formats() == frozenset({DocumentFormat.PDF})
    with pytest.raises(UnsupportedDocumentFormatError):
        registry.select("png", CONFIG)
    with BytesIO(b"image") as stream, pytest.raises(UnsupportedDocumentFormatError):
        engine.extract(ExtractionInput(DocumentFormat.PNG, 5, stream), CONFIG)


def test_missing_pypdf_is_reported_as_engine_unavailable(monkeypatch):
    def missing(_name):
        raise ModuleNotFoundError(PRIVATE_DIAGNOSTIC)

    monkeypatch.setattr(pdf_extractor, "import_module", missing)
    assert not NativePDFExtractor().is_available(CONFIG)
    with pytest.raises(EngineUnavailableError):
        create_default_registry().select("pdf", CONFIG, engine_name="pypdf_native")
    with pytest.raises(EngineUnavailableError) as error:
        extract(make_pdf(["Fixture"]))
    assert error.value.__context__ is None
    assert PRIVATE_DIAGNOSTIC not in repr(error.value)
