class ExtractionError(Exception):
    """Structured failure with a stable code and a content-free message."""

    code = "extraction_error"
    message = "Document extraction failed."

    def __init__(self) -> None:
        super().__init__(self.message)


class UnsupportedDocumentFormatError(ExtractionError):
    code = "unsupported_format"
    message = "The document format is not supported by an applicable engine."


class EngineUnavailableError(ExtractionError):
    code = "engine_unavailable"
    message = "No requested or compatible extraction engine is available."


class InvalidDocumentError(ExtractionError):
    code = "invalid_document"
    message = "The document is missing, invalid, or unreadable."


class ExtractionTimeoutError(ExtractionError):
    code = "extraction_timeout"
    message = "Document extraction exceeded its time limit."


class ResourceLimitExceededError(ExtractionError):
    code = "resource_limit_exceeded"
    message = "Document extraction exceeded a resource limit."


class EmptyExtractionResultError(ExtractionError):
    code = "empty_result"
    message = "The document did not yield any text."


class UnexpectedExtractionError(ExtractionError):
    code = "unexpected_failure"
    message = "An unexpected document extraction error occurred."
