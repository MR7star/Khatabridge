import logging
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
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
from backend.app.schemas import (
    DocumentFileType,
    DocumentReadResponse,
    DocumentResponse,
    DocumentStatus,
    DocumentUploadResponse,
    ErrorResponse,
    PaginatedResponse,
)
from backend.app.services import document_storage
from backend.app.services.document_validation import (
    MAX_DOCUMENT_BYTES,
    DocumentFormatError,
    DocumentTooLargeError,
    DocumentValidationError,
)


DOCUMENT_UPLOAD_PATH = "/businesses/{business_id}/documents"
DOCUMENT_PATH = f"{DOCUMENT_UPLOAD_PATH}/{{document_id}}"
# One file needs only a boundary and part headers. 64 KiB leaves room for
# encoding and client header variation while keeping each request bounded.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
MAX_DOCUMENT_REQUEST_BYTES = MAX_DOCUMENT_BYTES + MULTIPART_OVERHEAD_BYTES
INVALID_UPLOAD = "Provide exactly one document in the multipart file field."
OVERHEAD_EXCEEDED = "Multipart overhead exceeds the 64 KiB limit."
UPLOAD_FAILED = "An unexpected document upload error occurred."
MANAGEMENT_FAILED = "An unexpected document management error occurred."
DOCUMENT_NOT_FOUND = "Document not found"
DOCUMENT_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}
logger = logging.getLogger(__name__)


def get_upload_directory() -> Path:
    return document_storage.DEFAULT_UPLOAD_DIRECTORY


class MultipartOverheadError(MultiPartException):
    pass


class SingleDocumentParser(MultiPartParser):
    def __init__(self, request: Request):
        self.finished = False
        self.body_bytes = 0
        self.header_bytes = 0
        super().__init__(
            request.headers, self._complete_stream(request), max_files=1, max_fields=0
        )

    def on_end(self) -> None:
        self.finished = True

    def _count_header_bytes(self, size: int) -> None:
        self.header_bytes += size
        if self.header_bytes > MULTIPART_OVERHEAD_BYTES:
            raise MultipartOverheadError(OVERHEAD_EXCEEDED)

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count_header_bytes(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count_header_bytes(end - start)
        super().on_header_value(data, start, end)

    async def _complete_stream(self, request: Request):
        async for chunk in request.stream():
            self.body_bytes += len(chunk)
            for start in range(0, len(chunk), MULTIPART_OVERHEAD_BYTES):
                yield chunk[start : start + MULTIPART_OVERHEAD_BYTES]
        # Raise inside the parser's read loop so it closes any partial file.
        if not self.finished:
            raise MultiPartException("Incomplete multipart body.")


async def parse_upload(request: Request):
    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1:
        raise HTTPException(422, detail=INVALID_UPLOAD)
    media_type, options = parse_options_header(content_types[0])
    boundary = options.get(b"boundary", b"")
    if media_type != b"multipart/form-data" or not 1 <= len(boundary) <= 70:
        raise HTTPException(422, detail=INVALID_UPLOAD)
    try:
        parser = SingleDocumentParser(request)
        form = await parser.parse()
    except MultipartOverheadError:
        raise HTTPException(413, detail=OVERHEAD_EXCEEDED) from None
    except (MultiPartException, FormParserError, ClientDisconnect):
        raise HTTPException(422, detail=INVALID_UPLOAD) from None
    except OSError:
        raise HTTPException(500, detail=UPLOAD_FAILED) from None
    file = form.get("file")
    if isinstance(file, UploadFile) and parser.body_bytes - (file.size or 0) > MULTIPART_OVERHEAD_BYTES:
        await form.close()
        raise HTTPException(413, detail=OVERHEAD_EXCEEDED)
    return form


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


def business_documents(db: Session, business: Business):
    return db.query(Document).filter(Document.business_id == business.id)


def get_business_document(
    db: Session, business: Business, document_id: int, *, lock: bool = False
) -> Document:
    query = business_documents(db, business).filter(Document.id == document_id)
    if lock:
        query = query.with_for_update()
    document = query.one_or_none()
    if document is None:
        raise HTTPException(404, detail=DOCUMENT_NOT_FOUND)
    return document


def stored_path(document: Document) -> str:
    return document_storage.validate_document_reference(
        document.file_path, document.business_id, document.stored_filename, document.file_type
    )


class DocumentDownload(StreamingResponse):
    def __init__(self, file: BinaryIO, document: Document):
        encoded = quote(document.original_filename, safe="")
        fallback = (
            encoded if encoded == document.original_filename else f"document.{document.file_type}"
        )
        disposition = f'attachment; filename="{fallback}"; ' f"filename*=UTF-8''{encoded}"
        super().__init__(
            iter(lambda: file.read(64 * 1024), b""),
            media_type=DOCUMENT_MEDIA_TYPES[document.file_type],
            headers={
                "Content-Disposition": disposition,
                "Cache-Control": "private, no-store",
                "Content-Length": str(document.file_size),
            },
        )
        self.file = file

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        except OSError:
            logger.error("Document download stream failed.")
            raise RuntimeError("Document download stream failed.") from None
        finally:
            self.file.close()


def remove_document(db: Session, document: Document, upload_directory: Path) -> None:
    if document.processing_status == "processing":
        raise HTTPException(409, detail="Document is being processed.")

    file_path = stored_path(document)
    try:
        staged = document_storage.stage_document_deletion(
            file_path, upload_directory=upload_directory
        )
    except document_storage.DocumentDeletionPendingError:
        raise HTTPException(409, detail="Document deletion is pending.") from None
    except document_storage.DocumentFileBusyError:
        raise HTTPException(409, detail="Document file is busy. Retry deletion.") from None

    try:
        deleted = db.query(Document).filter(
            Document.id == document.id,
            Document.business_id == document.business_id,
            Document.processing_status != "processing",
        ).delete(synchronize_session=False)
        if not deleted:
            raise HTTPException(404, detail=DOCUMENT_NOT_FOUND)
        db.commit()
    except (SQLAlchemyError, HTTPException):
        # Keep the row lock when possible until the file is back in place.
        try:
            if staged:
                document_storage.restore_staged_document(
                    file_path, upload_directory=upload_directory
                )
        except (OSError, document_storage.DocumentStorageError):
            logger.error("Document deletion file restoration failed.")
        finally:
            db.rollback()
        raise

    if staged:
        try:
            document_storage.delete_document(
                file_path, upload_directory=upload_directory, staged=True
            )
        except (OSError, document_storage.DocumentStorageError):
            # The row is gone. Leave the inaccessible file staged for cleanup.
            logger.error("Document deletion staging cleanup failed.")


class DocumentRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except (SQLAlchemyError, OSError, document_storage.DocumentStorageError):
                raise HTTPException(500, detail=MANAGEMENT_FAILED) from None

        return handle


def management_errors(*, conflict: bool = False):
    descriptions = {
        401: "A valid bearer token is required.",
        404: "Business or document not found.",
        422: "A path or query parameter failed validation.",
        500: "An unexpected storage or database error occurred.",
    }
    if conflict:
        descriptions[409] = "Document processing, a pending deletion, or a busy file prevented deletion."
    return {
        code: {"model": ErrorResponse, "description": description}
        for code, description in descriptions.items()
    }


def create_document_router(
    get_db: Callable, get_owned_business: Callable
) -> APIRouter:
    router = APIRouter(tags=["Documents"], route_class=DocumentRoute)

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

    @router.get(
        DOCUMENT_UPLOAD_PATH,
        response_model=PaginatedResponse[DocumentResponse],
        summary="List documents for an owned business",
        responses=management_errors(),
    )
    def list_documents(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        processing_status: DocumentStatus | None = None,
        file_type: DocumentFileType | None = None,
        business: Business = Depends(get_owned_business),
        db: Session = Depends(get_db),
    ):
        query = business_documents(db, business)
        if processing_status is not None:
            query = query.filter(Document.processing_status == processing_status)
        if file_type is not None:
            query = query.filter(Document.file_type == file_type)
        total_items = query.count()
        total_pages = (total_items + page_size - 1) // page_size
        documents = []
        if page <= total_pages:
            documents = (
                query.order_by(Document.created_at.desc(), Document.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
                .all()
            )
        return {
            "items": documents,
            "page": page,
            "page_size": page_size,
            "total_items": total_items,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_previous": total_items > 0 and page > 1,
        }

    @router.get(
        DOCUMENT_PATH,
        response_model=DocumentReadResponse,
        summary="Read document metadata",
        responses=management_errors(),
    )
    def read_document(
        document_id: int,
        business: Business = Depends(get_owned_business),
        db: Session = Depends(get_db),
    ):
        return {"document": get_business_document(db, business, document_id)}

    @router.get(
        f"{DOCUMENT_PATH}/download",
        response_class=StreamingResponse,
        summary="Download a private document as an attachment",
        responses={
            200: {
                "description": "Original uploaded file.",
                "content": {
                    media_type: {"schema": {"type": "string", "format": "binary"}}
                    for media_type in sorted(set(DOCUMENT_MEDIA_TYPES.values()))
                },
            },
            **management_errors(),
        },
    )
    def download_document(
        document_id: int,
        business: Business = Depends(get_owned_business),
        db: Session = Depends(get_db),
        upload_directory: Path = Depends(get_upload_directory),
    ) -> StreamingResponse:
        document = get_business_document(db, business, document_id)
        try:
            file = document_storage.open_document(
                stored_path(document), upload_directory=upload_directory,
                expected_size=document.file_size,
            )
        except FileNotFoundError:
            raise HTTPException(404, detail=DOCUMENT_NOT_FOUND) from None
        return DocumentDownload(file, document)

    @router.delete(
        DOCUMENT_PATH,
        status_code=204,
        response_class=Response,
        summary="Delete a document and its stored file",
        responses=management_errors(conflict=True),
    )
    def delete_owned_document(
        document_id: int,
        business: Business = Depends(get_owned_business),
        db: Session = Depends(get_db),
        upload_directory: Path = Depends(get_upload_directory),
    ) -> Response:
        document = get_business_document(db, business, document_id, lock=True)
        remove_document(db, document, upload_directory)
        return Response(status_code=204)

    return router
