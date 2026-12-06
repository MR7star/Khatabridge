import logging
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from python_multipart.exceptions import FormParserError
from python_multipart.multipart import parse_options_header
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from backend.app.models import Business, Document
from backend.app.schemas import DocumentResponse, DocumentUploadResponse, ErrorResponse
from backend.app.services import document_storage
from backend.app.services.document_validation import (
    MAX_DOCUMENT_BYTES,
    DocumentFormatError,
    DocumentTooLargeError,
    DocumentValidationError,
)


DOCUMENT_UPLOAD_PATH = "/businesses/{business_id}/documents"
# One file needs only a boundary and part headers. 64 KiB leaves room for
# encoding and client header variation while keeping each request bounded.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
MAX_DOCUMENT_REQUEST_BYTES = MAX_DOCUMENT_BYTES + MULTIPART_OVERHEAD_BYTES
INVALID_UPLOAD = "Provide exactly one document in the multipart file field."
UPLOAD_FAILED = "An unexpected document upload error occurred."
logger = logging.getLogger(__name__)


def get_upload_directory() -> Path:
    return document_storage.DEFAULT_UPLOAD_DIRECTORY


class SingleDocumentParser(MultiPartParser):
    def __init__(self, request: Request):
        self.finished = False
        super().__init__(
            request.headers, self._complete_stream(request), max_files=1, max_fields=0
        )

    def on_end(self) -> None:
        self.finished = True

    async def _complete_stream(self, request: Request):
        async for chunk in request.stream():
            for start in range(0, len(chunk), MULTIPART_OVERHEAD_BYTES):
                yield chunk[start : start + MULTIPART_OVERHEAD_BYTES]
        # Raise inside the parser's read loop so it closes any partial file.
        if not self.finished:
            raise MultiPartException("Incomplete multipart body.")


async def parse_upload(request: Request):
    media_type, options = parse_options_header(request.headers.get("content-type"))
    boundary = options.get(b"boundary", b"")
    if media_type != b"multipart/form-data" or not 1 <= len(boundary) <= 70:
        raise HTTPException(422, detail=INVALID_UPLOAD)
    try:
        return await SingleDocumentParser(request).parse()
    except (MultiPartException, FormParserError, ClientDisconnect):
        raise HTTPException(422, detail=INVALID_UPLOAD) from None
    except OSError:
        raise HTTPException(500, detail=UPLOAD_FAILED) from None


def persist_upload(
    file: UploadFile, business: Business, db: Session, upload_directory: Path
) -> DocumentUploadResponse:
    try:
        metadata = document_storage.store_document(
            file.file, file.filename or "", business.id, upload_directory=upload_directory
        )
    except DocumentTooLargeError as exc:
        raise HTTPException(413, detail=str(exc)) from None
    except DocumentFormatError as exc:
        raise HTTPException(415, detail=str(exc)) from None
    except DocumentValidationError as exc:
        raise HTTPException(400, detail=str(exc)) from None
    except (OSError, document_storage.DocumentStorageError):
        raise HTTPException(500, detail=UPLOAD_FAILED) from None

    document = Document(**metadata, processing_status="uploaded")
    try:
        db.add(document)
        db.flush()
        db.refresh(document)
        response = DocumentUploadResponse(document=DocumentResponse.model_validate(document))
        db.commit()
    except (SQLAlchemyError, ValidationError):
        try:
            db.rollback()
        except SQLAlchemyError:
            logger.error("Document upload rollback failed.")
        try:
            document_storage.delete_document(
                metadata["file_path"], upload_directory=upload_directory
            )
        except (OSError, document_storage.DocumentStorageError):
            logger.error("Document upload file cleanup failed.")
        raise HTTPException(500, detail=UPLOAD_FAILED) from None
    return response


def create_document_router(
    get_db: Callable, get_owned_business: Callable
) -> APIRouter:
    router = APIRouter(tags=["Documents"])

    @router.post(
        DOCUMENT_UPLOAD_PATH,
        status_code=201,
        response_model=DocumentUploadResponse,
        summary="Upload a document to an owned business",
        responses={
            code: {"model": ErrorResponse, "description": description}
            for code, description in {
                400: "Empty file, invalid filename, or invalid Content-Length.",
                401: "A valid bearer token is required.",
                404: "Business not found.",
                413: "File or multipart request is too large.",
                415: "Unsupported document format or signature mismatch.",
                422: "Missing or malformed upload field or invalid business ID.",
                500: "The upload could not be stored.",
            }.items()
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "multipart/form-data": {
                        "schema": {
                            "type": "object",
                            "required": ["file"],
                            "additionalProperties": False,
                            "properties": {
                                "file": {"type": "string", "format": "binary"}
                            },
                        }
                    }
                },
            }
        },
    )
    async def upload_document(
        request: Request,
        business: Business = Depends(get_owned_business),
        db: Session = Depends(get_db),
        upload_directory: Path = Depends(get_upload_directory),
    ) -> DocumentUploadResponse:
        # Parse after authentication and ownership checks have succeeded.
        form = await parse_upload(request)
        try:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise HTTPException(422, detail=INVALID_UPLOAD)
            return await run_in_threadpool(persist_upload, file, business, db, upload_directory)
        finally:
            await form.close()

    return router
