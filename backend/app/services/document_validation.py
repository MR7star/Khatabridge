import re
import unicodedata
from pathlib import PurePath


MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_FILENAME_LENGTH = 255
_SIGNATURES = {
    "pdf": b"%PDF-",
    "jpg": b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
    "png": b"\x89PNG\r\n\x1a\n",
}
SIGNATURE_BYTES = max(map(len, _SIGNATURES.values()))
_INVALID_CHARACTERS = frozenset('<>:"/\\|?*')
_RESERVED_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])")


class DocumentValidationError(ValueError):
    """The supplied document does not meet the upload requirements."""


class DocumentFormatError(DocumentValidationError):
    """The format is unsupported or does not match the declared extension."""


class DocumentTooLargeError(DocumentValidationError):
    """The document exceeds the file size limit."""


def validate_filename(filename: str) -> tuple[str, str]:
    """Return a normalized label and its lowercase extension, without the dot."""
    name = unicodedata.normalize("NFC", filename)
    if any(
        char in _INVALID_CHARACTERS or unicodedata.category(char) in {"Cc", "Cf", "Cs"}
        for char in name
    ):
        raise DocumentValidationError("Document filename contains invalid characters.")

    name = name.strip()
    if (
        not name
        or name.startswith(".")
        or name.endswith(".")
        or len(name) > MAX_FILENAME_LENGTH
    ):
        raise DocumentValidationError("Document filename is invalid.")
    if _RESERVED_NAME.fullmatch(name.split(".", 1)[0].rstrip().upper()):
        raise DocumentValidationError("Document filename is reserved.")

    file_type = PurePath(name).suffix[1:].lower()
    if file_type not in _SIGNATURES:
        raise DocumentFormatError("Document extension must be PDF, JPG, JPEG, or PNG.")
    return name, file_type


def validate_signature(file_type: str, header: bytes) -> None:
    """Check the format prefix as a preliminary check only."""
    if not header:
        raise DocumentValidationError("Document is empty.")
    signature = _SIGNATURES.get(file_type)
    if signature is None or not header.startswith(signature):
        raise DocumentFormatError("Document content does not match its extension.")
