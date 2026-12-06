from datetime import date, datetime
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, field_validator


def decimal_response_string(value: Any) -> str:
    if isinstance(value, Decimal):
        amount = value
    elif isinstance(value, str):
        amount = Decimal(value)
    else:
        # Business.monthly_revenue is an existing Float column. Converting its
        # string representation avoids JSON float output without changing the
        # existing database model in this phase.
        amount = Decimal(str(value))
    return format(amount, ".4f")


class ErrorResponse(BaseModel):
    detail: str | list[dict[str, Any]]


class MessageResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: Literal["healthy", "alive"]


class DependencyStatus(BaseModel):
    postgresql: Literal["available", "unavailable"]
    redis: Literal["available", "unavailable"]


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    dependencies: DependencyStatus


class UserRegistrationResponse(BaseModel):
    id: int
    login_identifier: str


class LoginTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"]
    expires_in: int


class BusinessProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    business_name: str
    owner_name: str
    business_type: str
    monthly_revenue: str

    @field_validator("monthly_revenue", mode="before")
    @classmethod
    def format_monthly_revenue(cls, value: Any) -> str:
        return decimal_response_string(value)


class BusinessCreateResponse(BaseModel):
    message: str
    business: BusinessProfileResponse


class BusinessReadResponse(BaseModel):
    business: BusinessProfileResponse


class BusinessListResponse(BaseModel):
    businesses: list[BusinessProfileResponse]


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    transaction_date: date
    description: str
    amount: str
    transaction_type: Literal["income", "expense"]
    category: str | None
    created_at: datetime

    @field_validator("amount", mode="before")
    @classmethod
    def format_amount(cls, value: Any) -> str:
        return decimal_response_string(value)


class TransactionCreateResponse(BaseModel):
    transaction: TransactionResponse


DocumentFileType = Literal["pdf", "jpg", "jpeg", "png"]
DocumentStatus = Literal["uploaded", "processing", "completed", "failed"]


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    original_filename: str
    file_type: DocumentFileType
    file_size: int
    processing_status: DocumentStatus
    created_at: datetime


class DocumentUploadResponse(BaseModel):
    document: DocumentResponse


class DocumentReadResponse(BaseModel):
    document: DocumentResponse


ItemT = TypeVar("ItemT")


class PaginatedResponse(BaseModel, Generic[ItemT]):
    items: list[ItemT]
    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_previous: bool


class BusinessSummaryResponse(BaseModel):
    total_income: str
    total_expenses: str
    net_cash_flow: str
    transaction_count: int


class MonthlySummaryItemResponse(BaseModel):
    month: str
    total_income: str
    total_expenses: str
    net_cash_flow: str
    transaction_count: int


class MonthlySummaryResponse(BaseModel):
    monthly_summaries: list[MonthlySummaryItemResponse]


class CategorySummaryItemResponse(BaseModel):
    category: str
    total_income: str
    total_expenses: str
    net_cash_flow: str
    transaction_count: int


class CategorySummaryResponse(BaseModel):
    category_summaries: list[CategorySummaryItemResponse]
