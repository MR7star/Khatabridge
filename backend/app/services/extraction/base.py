from typing import Protocol

from .configuration import ExtractionConfiguration
from .types import DocumentFormat, ExtractionInput, ExtractionResult


class ExtractionEngine(Protocol):
    """Contract for an adapter with no web or persistence dependencies."""

    @property
    def name(self) -> str:
        """Stable, lowercase engine identifier."""
        ...

    @property
    def supported_formats(self) -> frozenset[DocumentFormat]:
        """Canonical formats the engine can process."""
        ...

    def is_available(self, configuration: ExtractionConfiguration) -> bool:
        """Report whether the engine and selected settings can be used."""
        ...

    def extract(
        self, document: ExtractionInput, configuration: ExtractionConfiguration
    ) -> ExtractionResult:
        """Read the borrowed stream and return a result or raise ExtractionError.

        Adapters translate provider failures into safe extraction exceptions.
        They must leave closing the input to its owner and must not log its contents.
        """
        ...
