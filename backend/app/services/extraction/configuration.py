import re
from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True, slots=True)
class ExtractionConfiguration:
    """Validated settings that future adapters and orchestration must enforce."""

    max_pdf_pages: int = 50
    max_image_width: int = 10_000
    max_image_height: int = 10_000
    max_image_pixels: int = 25_000_000
    max_text_characters: int = 500_000
    max_duration_seconds: int = 120
    pdf_render_dpi: int = 200
    ocr_language: str = "eng"
    max_concurrent_jobs: int = 2

    _RANGES: ClassVar[dict[str, tuple[int, int]]] = {
        "max_pdf_pages": (1, 500),
        "max_image_width": (1, 20_000),
        "max_image_height": (1, 20_000),
        "max_image_pixels": (1, 100_000_000),
        "max_text_characters": (1, 5_000_000),
        "max_duration_seconds": (1, 600),
        "pdf_render_dpi": (72, 600),
        "max_concurrent_jobs": (1, 16),
    }

    def __post_init__(self) -> None:
        for setting, (lower, upper) in self._RANGES.items():
            value = getattr(self, setting)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"{setting} must be an integer between {lower} and {upper}.")
        if not isinstance(self.ocr_language, str) or not re.fullmatch(r"[a-z]{3}", self.ocr_language):
            raise ValueError("ocr_language must be a three-letter lowercase language code.")
