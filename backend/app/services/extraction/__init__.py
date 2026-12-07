"""Engine contracts for private document extraction."""

from .base import ExtractionEngine
from .configuration import ExtractionConfiguration
from .exceptions import ExtractionError
from .pdf_extractor import NativePDFExtractor
from .registry import ExtractionEngineRegistry, create_default_registry
from .types import (
    DocumentFormat,
    ExtractionInput,
    ExtractionMethod,
    ExtractionResult,
    ExtractionWarning,
    PageExtractionResult,
)

__all__ = [
    "DocumentFormat",
    "ExtractionConfiguration",
    "ExtractionEngine",
    "ExtractionEngineRegistry",
    "ExtractionError",
    "ExtractionInput",
    "ExtractionMethod",
    "ExtractionResult",
    "ExtractionWarning",
    "NativePDFExtractor",
    "PageExtractionResult",
    "create_default_registry",
]
