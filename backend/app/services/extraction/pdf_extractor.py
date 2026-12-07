import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from importlib import import_module
from threading import Lock
from time import monotonic
from types import ModuleType

from .configuration import ExtractionConfiguration
from .exceptions import (
    EngineUnavailableError,
    ExtractionError,
    ExtractionTimeoutError,
    InvalidDocumentError,
    ResourceLimitExceededError,
    UnexpectedExtractionError,
    UnsupportedDocumentFormatError,
)
from .types import (
    DocumentFormat,
    ExtractionInput,
    ExtractionMethod,
    ExtractionResult,
    ExtractionWarning,
    PageExtractionResult,
)


_MAX_DECODED_STREAM_BYTES = 16 * 1024 * 1024
_PAGE_SEPARATOR_LENGTH = 2  # ExtractionResult.text joins pages with two newlines.


@dataclass(slots=True)
class _ParserDiagnostics:
    limit_errors: tuple[type[BaseException], ...]
    warnings: int = 0
    limit_reached: bool = False


_diagnostics = ContextVar[_ParserDiagnostics | None]("pdf_parser_diagnostics", default=None)
_logger_lock = Lock()
_active_captures = 0
_restore_parser_logging = None


def _install_parser_redaction():
    old_factory = logging.getLogRecordFactory()
    parser_logger = logging.getLogger("pypdf")
    old_level = parser_logger.level

    def safe_record(name, level, pathname, lineno, msg, args, exc_info, func=None, sinfo=None, **kwargs):
        state = _diagnostics.get()
        if state is not None and (name == "pypdf" or name.startswith("pypdf.")):
            if level >= logging.WARNING:
                state.warnings += 1
                # pypdf logs some nested form failures instead of raising them.
                values = args[0].values() if len(args) == 1 and isinstance(args[0], dict) else args
                if any(isinstance(value, state.limit_errors) for value in values):
                    state.limit_reached = True
            # Redact before dispatch, including for handlers attached to child loggers.
            msg, args, exc_info, sinfo = "PDF parser diagnostic.", (), None, None
        return old_factory(name, level, pathname, lineno, msg, args, exc_info, func, sinfo, **kwargs)

    logging.setLogRecordFactory(safe_record)
    parser_logger.setLevel(logging.WARNING)

    def restore():
        if logging.getLogRecordFactory() is safe_record:
            logging.setLogRecordFactory(old_factory)
        parser_logger.setLevel(old_level)

    return restore


@contextmanager
def _capture_parser_diagnostics(limit_errors: tuple[type[BaseException], ...]) -> Iterator[_ParserDiagnostics]:
    global _active_captures, _restore_parser_logging
    with _logger_lock:
        if _active_captures == 0:
            _restore_parser_logging = _install_parser_redaction()
        _active_captures += 1
    state = _ParserDiagnostics(limit_errors)
    token = _diagnostics.set(state)
    try:
        yield state
    finally:
        _diagnostics.reset(token)
        with _logger_lock:
            _active_captures -= 1
            if _active_captures == 0:
                assert _restore_parser_logging is not None
                _restore_parser_logging()
                _restore_parser_logging = None


def _load_pypdf() -> ModuleType:
    try:
        return import_module("pypdf")
    except ImportError:
        failure = EngineUnavailableError()
    except Exception:
        failure = UnexpectedExtractionError()
    raise failure


def _check_progress(
    started: float, configuration: ExtractionConfiguration, diagnostics: _ParserDiagnostics
) -> float:
    if diagnostics.limit_reached:
        raise ResourceLimitExceededError()
    elapsed = monotonic() - started
    if elapsed >= configuration.max_duration_seconds:
        raise ExtractionTimeoutError()
    return elapsed


class NativePDFExtractor:
    """Extract embedded text from a borrowed, validated PDF stream."""

    name = "pypdf_native"
    supported_formats = frozenset({DocumentFormat.PDF})

    def is_available(self, configuration: ExtractionConfiguration) -> bool:
        try:
            _load_pypdf()
        except EngineUnavailableError:
            return False
        return True

    def extract(
        self, document: ExtractionInput, configuration: ExtractionConfiguration
    ) -> ExtractionResult:
        if document.file_format not in self.supported_formats:
            raise UnsupportedDocumentFormatError()

        started = monotonic()
        pdf = _load_pypdf()
        limit_errors = (pdf.errors.LimitReachedError, MemoryError, RecursionError)
        try:
            with _capture_parser_diagnostics(limit_errors) as diagnostics:
                return self._extract_pdf(pdf, document, configuration, started, diagnostics)
        except ExtractionError:
            raise
        except limit_errors:
            failure = ResourceLimitExceededError()
        except (pdf.errors.PyPdfError, pdf.errors.DependencyError, OSError):
            failure = InvalidDocumentError()
        except Exception:
            failure = UnexpectedExtractionError()
        # Raising after the handler also drops the raw parser exception chain.
        raise failure

    def _extract_pdf(
        self,
        pdf: ModuleType,
        document: ExtractionInput,
        configuration: ExtractionConfiguration,
        started: float,
        diagnostics: _ParserDiagnostics,
    ) -> ExtractionResult:
        pages = []
        character_count = 0
        _check_progress(started, configuration, diagnostics)
        document.stream.seek(0)
        with pdf.apply_configuration(
            page_tree_maximum_entries=max(256, 4 * configuration.max_pdf_pages),
            page_tree_maximum_page_entries=32_768,
            array_based_stream_maximum_output_length=_MAX_DECODED_STREAM_BYTES,
            zlib_maximum_output_length=_MAX_DECODED_STREAM_BYTES,
            lzw_maximum_output_length=_MAX_DECODED_STREAM_BYTES,
            run_length_maximum_output_length=_MAX_DECODED_STREAM_BYTES,
            brotli_maximum_output_length=_MAX_DECODED_STREAM_BYTES,
            stream_decoding_work_maximum_length=2 * _MAX_DECODED_STREAM_BYTES,
            jbig2dec_binary=None,
        ), pdf.PdfReader(document.stream, strict=True) as reader:
            _check_progress(started, configuration, diagnostics)
            if reader.is_encrypted:
                raise InvalidDocumentError()
            page_count = len(reader.pages)
            _check_progress(started, configuration, diagnostics)
            if page_count > configuration.max_pdf_pages:
                raise ResourceLimitExceededError()

            for index in range(page_count):
                _check_progress(started, configuration, diagnostics)
                warnings_before = diagnostics.warnings
                text = reader.pages[index].extract_text()
                _check_progress(started, configuration, diagnostics)
                character_count += len(text) + (_PAGE_SEPARATOR_LENGTH if index else 0)
                if character_count > configuration.max_text_characters:
                    raise ResourceLimitExceededError()

                warnings = []
                if not text.strip():
                    warnings.append(ExtractionWarning.NO_EXTRACTABLE_TEXT)
                if diagnostics.warnings != warnings_before:
                    warnings.append(ExtractionWarning.PARSER_WARNING)
                pages.append(PageExtractionResult(
                    page_number=index + 1,
                    method=ExtractionMethod.NATIVE_TEXT,
                    text=text,
                    warnings=tuple(warnings),
                ))

        duration = _check_progress(started, configuration, diagnostics)
        document_warnings = []
        if diagnostics.warnings or any(page.warnings for page in pages):
            document_warnings.append(ExtractionWarning.PARTIAL_TEXT)
        if diagnostics.warnings:
            document_warnings.append(ExtractionWarning.PARSER_WARNING)
        return ExtractionResult(self.name, tuple(pages), duration, warnings=tuple(document_warnings))
