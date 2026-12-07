from .base import ExtractionEngine
from .configuration import ExtractionConfiguration
from .exceptions import (
    EngineUnavailableError,
    UnexpectedExtractionError,
    UnsupportedDocumentFormatError,
)
from .pdf_extractor import NativePDFExtractor
from .types import DocumentFormat, validate_engine_name


class ExtractionEngineRegistry:
    """Register trusted adapters at setup and select a compatible available one."""

    def __init__(self) -> None:
        self._engines: dict[str, tuple[int, ExtractionEngine]] = {}

    def register(self, engine: ExtractionEngine, *, priority: int = 0) -> None:
        name = engine.name
        validate_engine_name(name)
        if name in self._engines:
            raise ValueError("An extraction engine with this name is already registered.")
        if type(priority) is not int:
            raise ValueError("Engine priority must be an integer.")
        formats = engine.supported_formats
        if not isinstance(formats, frozenset) or not formats or any(
            not isinstance(file_format, DocumentFormat) for file_format in formats
        ):
            raise ValueError("An engine must declare supported document formats.")
        self._engines[name] = (priority, engine)

    def supported_formats(self) -> frozenset[DocumentFormat]:
        """Report declared formats, including those whose engines are unavailable."""
        return frozenset(
            file_format
            for _, engine in self._engines.values()
            for file_format in engine.supported_formats
        )

    def select(
        self,
        file_format: str,
        configuration: ExtractionConfiguration,
        *,
        engine_name: str | None = None,
    ) -> ExtractionEngine:
        """Prefer higher priorities and break ties by engine name."""
        target = DocumentFormat.parse(file_format)
        if engine_name is None:
            names = sorted(self._engines, key=lambda name: (-self._engines[name][0], name))
        elif engine_name in self._engines:
            names = [engine_name]
        else:
            raise EngineUnavailableError()

        compatible = [
            self._engines[name][1]
            for name in names
            if target in self._engines[name][1].supported_formats
        ]
        if not compatible:
            raise UnsupportedDocumentFormatError()
        for engine in compatible:
            try:
                available = engine.is_available(configuration)
            except Exception:
                raise UnexpectedExtractionError() from None
            if available:
                return engine
        raise EngineUnavailableError()


def create_default_registry() -> ExtractionEngineRegistry:
    """Build the registry for in-process callers without starting any engines."""
    registry = ExtractionEngineRegistry()
    registry.register(NativePDFExtractor())
    return registry
