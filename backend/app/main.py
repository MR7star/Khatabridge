import os
import hashlib
import hmac
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

import jwt
import redis
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pwdlib import PasswordHash
from sqlalchemy import (
    create_engine,
    text,
)
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.app.database import validate_application_database_url
from backend.app.http_security import (
    MAX_REQUEST_BODY_BYTES_ENV,
    RequestBodyLimitMiddleware,
    SecurityHeadersMiddleware,
    configure_cors,
    parse_cors_configuration,
    validate_max_request_body_bytes,
)
from backend.app.models import Base, Business, Transaction, User
from backend.app.routers.documents import (
    DOCUMENT_UPLOAD_PATH,
    MAX_DOCUMENT_REQUEST_BYTES,
    create_document_router,
)
from backend.app.schemas import (
    BusinessCreateResponse,
    BusinessListResponse,
    BusinessReadResponse,
    BusinessSummaryResponse,
    CategorySummaryResponse,
    ErrorResponse,
    HealthResponse,
    LoginTokenResponse,
    MessageResponse,
    MonthlySummaryResponse,
    PaginatedResponse,
    ReadinessResponse,
    TransactionCreateResponse,
    TransactionResponse,
    UserRegistrationResponse,
)


DATABASE_URL = validate_application_database_url(os.environ.get("DATABASE_URL"))
MAX_REQUEST_BODY_BYTES = validate_max_request_body_bytes(
    os.environ.get(MAX_REQUEST_BODY_BYTES_ENV)
)
CORS_ALLOWED_ORIGINS, CORS_ALLOW_CREDENTIALS = parse_cors_configuration(
    os.environ.get("CORS_ALLOWED_ORIGINS"),
    os.environ.get("CORS_ALLOW_CREDENTIALS"),
)


def validate_jwt_secret(value: str | None) -> str:
    secret = value.strip() if value else ""
    normalized = re.sub(r"[^a-z0-9]", "", secret.lower())
    placeholders = (
        "placeholder",
        "replace",
        "example",
        "changeme",
        "yoursecret",
        "password",
    )
    if len(secret.encode("utf-8")) < 32 or any(
        marker in normalized for marker in placeholders
    ):
        raise RuntimeError(
            "JWT_SECRET_KEY must be a non-placeholder secret of at least 32 bytes"
        )
    return secret


JWT_SECRET_KEY = validate_jwt_secret(os.environ.get("JWT_SECRET_KEY"))

try:
    ACCESS_TOKEN_EXPIRE_MINUTES = int(
        os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    )
except ValueError as exc:
    raise RuntimeError(
        "ACCESS_TOKEN_EXPIRE_MINUTES must be a positive integer"
    ) from exc
if ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
    raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be a positive integer")

JWT_ALGORITHM = "HS256"
password_hasher = PasswordHash.recommended()
bearer_scheme = HTTPBearer(auto_error=False)


def positive_int_setting(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive integer")
    return value


def validate_rate_limit_storage_url(value: str | None) -> str:
    url = value.strip() if value else ""
    try:
        parsed = urlsplit(url)
        valid_port = parsed.port is None or 1 <= parsed.port <= 65535
    except ValueError:
        valid_port = False
        parsed = None
    if (
        not url
        or parsed is None
        or parsed.scheme not in {"redis", "rediss"}
        or not parsed.hostname
        or not valid_port
    ):
        raise RuntimeError(
            "RATE_LIMIT_STORAGE_URL must be a valid redis:// or rediss:// URL"
        )
    return url


RATE_LIMIT_STORAGE_URL = validate_rate_limit_storage_url(
    os.environ.get("RATE_LIMIT_STORAGE_URL")
)

LOGIN_LIMIT_PER_IDENTIFIER = positive_int_setting("LOGIN_LIMIT_PER_IDENTIFIER", 5)
LOGIN_LIMIT_PER_IP = positive_int_setting("LOGIN_LIMIT_PER_IP", 30)
LOGIN_LIMIT_WINDOW_SECONDS = positive_int_setting("LOGIN_LIMIT_WINDOW_SECONDS", 900)
REGISTRATION_LIMIT_PER_IP = positive_int_setting("REGISTRATION_LIMIT_PER_IP", 5)
REGISTRATION_LIMIT_WINDOW_SECONDS = positive_int_setting(
    "REGISTRATION_LIMIT_WINDOW_SECONDS", 3600
)

rate_limit_redis = redis.Redis.from_url(
    RATE_LIMIT_STORAGE_URL,
    socket_connect_timeout=2,
    socket_timeout=2,
)


@asynccontextmanager
async def lifespan(_app):
    try:
        yield
    finally:
        try:
            rate_limit_redis.close()
        finally:
            engine.dispose()


app = FastAPI(title="KhataBridge API", lifespan=lifespan)
app.add_middleware(
    RequestBodyLimitMiddleware,
    max_bytes=MAX_REQUEST_BODY_BYTES,
    multipart_post_limits={DOCUMENT_UPLOAD_PATH: MAX_DOCUMENT_REQUEST_BYTES},
)
configure_cors(app, CORS_ALLOWED_ORIGINS, CORS_ALLOW_CREDENTIALS)
app.add_middleware(SecurityHeadersMiddleware)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_rate_limit_store():
    return rate_limit_redis


_FIXED_WINDOW_COUNTER = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
local ttl = redis.call('TTL', KEYS[1])
return {count, ttl}
"""


def rate_limit_key(namespace: str, value: str) -> str:
    digest = hmac.new(
        JWT_SECRET_KEY.encode("utf-8"), value.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"khatabridge:ratelimit:{namespace}:{digest}"


def check_rate_limits(store, limits: list[tuple[str, int]], window_seconds: int):
    exceeded_ttls = []
    for key, limit in limits:
        count, ttl = store.eval(_FIXED_WINDOW_COUNTER, 1, key, window_seconds)
        if int(count) > limit:
            exceeded_ttls.append(max(1, int(ttl)))
    if exceeded_ttls:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Try again later.",
            headers={"Retry-After": str(max(exceeded_ttls))},
        )


def client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def error_response(description: str):
    return {"model": ErrorResponse, "description": description}


def rate_limit_response(description: str):
    return {
        "model": ErrorResponse,
        "description": description,
        "headers": {
            "Retry-After": {
                "description": "Seconds until another request may be attempted.",
                "schema": {"type": "integer", "minimum": 1},
            }
        },
    }


class BusinessProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    business_name: str = Field(min_length=1)
    owner_name: str = Field(min_length=1)
    business_type: str = Field(min_length=1)
    monthly_revenue: float = Field(ge=0)


class TransactionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    transaction_date: date
    description: str = Field(min_length=1)
    amount: Decimal = Field(
        gt=Decimal("0"),
        max_digits=18,
        decimal_places=4,
        allow_inf_nan=False,
        description=(
            "Positive finite monetary amount with at most 14 integer digits "
            "and 4 fractional digits. JSON numbers and decimal strings are accepted."
        ),
    )
    transaction_type: Literal["income", "expense"]
    category: str | None = Field(default=None, min_length=1)


class AuthCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login_identifier: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("login_identifier", mode="before")
    @classmethod
    def trim_login_identifier(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("password")
    @classmethod
    def reject_whitespace_password(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password must not be whitespace only")
        return value


DATABASE_ERROR_DETAIL = "An unexpected database error occurred"


def is_duplicate_login_identifier_error(error: IntegrityError, db: Session) -> bool:
    constraint_name = getattr(
        getattr(error.orig, "diag", None), "constraint_name", None
    )
    if constraint_name == "uq_users_login_identifier":
        return True
    return (
        db.get_bind().dialect.name == "sqlite"
        and str(error.orig) == "UNIQUE constraint failed: users.login_identifier"
    )


def commit_or_internal_error(db: Session, refresh=None):
    try:
        db.commit()
        if refresh is not None:
            db.refresh(refresh)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=DATABASE_ERROR_DETAIL,
        ) from None


@app.get(
    "/",
    response_model=MessageResponse,
    summary="Welcome",
    description="Returns the KhataBridge API welcome message.",
    status_code=status.HTTP_200_OK,
)
def root():
    return {"message": "Welcome to KhataBridge"}


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Legacy health status",
    description="Compatibility health response; use /health/live and /health/ready for probes.",
    status_code=status.HTTP_200_OK,
)
def health_check():
    return {"status": "healthy"}


@app.get(
    "/health/live",
    response_model=HealthResponse,
    summary="Liveness check",
    description="Confirms the API process is running without checking dependencies.",
    status_code=status.HTTP_200_OK,
)
def health_live():
    return {"status": "alive"}


@app.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness check",
    description="Checks PostgreSQL and Redis and reports each dependency without exposing connection details.",
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            "description": "One or more required dependencies are unavailable.",
        }
    },
)
def health_ready():
    dependencies = {"postgresql": "available", "redis": "available"}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except Exception:
        dependencies["postgresql"] = "unavailable"

    try:
        rate_limit_redis.ping()
    except Exception:
        dependencies["redis"] = "unavailable"

    if all(value == "available" for value in dependencies.values()):
        return {"status": "ready", "dependencies": dependencies}
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"status": "not_ready", "dependencies": dependencies},
    )


@app.post(
    "/auth/register",
    response_model=UserRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a user",
    description="Creates a user account using an Argon2 password hash; the password and hash are never returned.",
    responses={
        status.HTTP_409_CONFLICT: error_response(
            "The login identifier is already registered."
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "The request body failed validation."
        ),
        status.HTTP_429_TOO_MANY_REQUESTS: rate_limit_response(
            "The registration rate limit was exceeded."
        ),
        status.HTTP_413_CONTENT_TOO_LARGE: error_response(
            "The request body exceeds the configured size limit."
        ),
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            "An unexpected database error occurred."
        ),
    },
)
def register(
    credentials: AuthCredentials,
    request: Request,
    rate_limit_store=Depends(get_rate_limit_store),
    db: Session = Depends(get_db),
):
    check_rate_limits(
        rate_limit_store,
        [
            (
                rate_limit_key("registration-ip", client_ip(request)),
                REGISTRATION_LIMIT_PER_IP,
            )
        ],
        REGISTRATION_LIMIT_WINDOW_SECONDS,
    )
    user = User(
        login_identifier=credentials.login_identifier,
        password_hash=password_hasher.hash(credentials.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if is_duplicate_login_identifier_error(error, db):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Login identifier already registered",
            ) from None
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=DATABASE_ERROR_DETAIL,
        ) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=DATABASE_ERROR_DETAIL,
        ) from None
    try:
        db.refresh(user)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=DATABASE_ERROR_DETAIL,
        ) from None
    return {"id": user.id, "login_identifier": user.login_identifier}


@app.post(
    "/auth/login",
    response_model=LoginTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Log in",
    description="Verifies credentials and returns a short-lived bearer access token.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response("Credentials are invalid."),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "The request body failed validation."
        ),
        status.HTTP_429_TOO_MANY_REQUESTS: rate_limit_response(
            "The login rate limit was exceeded."
        ),
    },
)
def login(
    credentials: AuthCredentials,
    request: Request,
    rate_limit_store=Depends(get_rate_limit_store),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    check_rate_limits(
        rate_limit_store,
        [
            (
                rate_limit_key("login-identifier", credentials.login_identifier),
                LOGIN_LIMIT_PER_IDENTIFIER,
            ),
            (rate_limit_key("login-ip", ip), LOGIN_LIMIT_PER_IP),
        ],
        LOGIN_LIMIT_WINDOW_SECONDS,
    )
    user = (
        db.query(User)
        .filter(User.login_identifier == credentials.login_identifier)
        .first()
    )
    if user is None or not password_hasher.verify(
        credentials.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect login identifier or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    }


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": expires_at},
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        subject = payload.get("sub")
        user_id = int(subject) if isinstance(subject, str) else None
    except (InvalidTokenError, TypeError, ValueError):
        raise unauthorized from None

    if user_id is None:
        raise unauthorized
    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


def get_owned_business(
    business_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Business:
    business = (
        db.query(Business)
        .filter(Business.id == business_id, Business.owner_id == current_user.id)
        .first()
    )
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Business not found"
        )
    return business


app.include_router(create_document_router(get_db, get_owned_business))


@app.post(
    "/businesses",
    response_model=BusinessCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a business profile",
    description="Creates a business owned by the authenticated user. Ownership fields are assigned by the server.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "The profile failed validation."
        ),
        status.HTTP_413_CONTENT_TOO_LARGE: error_response(
            "The request body exceeds the configured size limit."
        ),
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            "An unexpected database error occurred."
        ),
    },
)
def create_business(
    profile: BusinessProfile,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    business = Business(**profile.model_dump(), owner_id=current_user.id)
    db.add(business)
    commit_or_internal_error(db, business)
    return {"message": "Business profile received", "business": business}


@app.get(
    "/businesses",
    response_model=BusinessListResponse,
    status_code=status.HTTP_200_OK,
    summary="List the current user's businesses",
    description="Returns business profiles owned by the authenticated user, ordered by ID.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
    },
)
def list_businesses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    businesses = (
        db.query(Business)
        .filter(Business.owner_id == current_user.id)
        .order_by(Business.id.asc())
        .all()
    )
    return {"businesses": businesses}


@app.get(
    "/businesses/{business_id}",
    response_model=BusinessReadResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a business profile",
    description="Returns a business profile only when it belongs to the authenticated user.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_404_NOT_FOUND: error_response("Business not found."),
    },
)
def get_business(business: Business = Depends(get_owned_business)):
    return {"business": business}


@app.post(
    "/businesses/{business_id}/transactions",
    response_model=TransactionCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a transaction",
    description="Creates an income or expense transaction for a business owned by the authenticated user. Amounts support at most four decimal places.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_404_NOT_FOUND: error_response("Business not found."),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "The transaction failed validation."
        ),
        status.HTTP_413_CONTENT_TOO_LARGE: error_response(
            "The request body exceeds the configured size limit."
        ),
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            "An unexpected database error occurred."
        ),
    },
)
def create_transaction(
    business_id: int,
    transaction_data: TransactionCreate,
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    transaction = Transaction(
        business_id=business.id,
        **transaction_data.model_dump(),
    )
    db.add(transaction)
    commit_or_internal_error(db, transaction)
    return {"transaction": transaction}


@app.get(
    "/businesses/{business_id}/transactions",
    response_model=PaginatedResponse[TransactionResponse],
    status_code=status.HTTP_200_OK,
    summary="List business transactions",
    description="Lists a page of transactions for an owned business, newest transaction date first. Category matching is exact after trimming the query value; filtering is applied before pagination.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_404_NOT_FOUND: error_response("Business not found."),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "A query parameter failed validation."
        ),
    },
)
def list_transactions(
    business_id: int,
    page: int = Query(default=1, ge=1, description="One-based page number."),
    page_size: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Number of transactions per page (maximum 100).",
    ),
    category: str | None = Query(
        default=None,
        description="Optional exact category filter; surrounding whitespace is trimmed.",
    ),
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    transactions_query = db.query(Transaction).filter(
        Transaction.business_id == business.id
    )
    if category is not None:
        transactions_query = transactions_query.filter(
            Transaction.category == category.strip()
        )
    total_items = transactions_query.order_by(None).count()
    total_pages = (total_items + page_size - 1) // page_size
    transactions = (
        transactions_query.order_by(
            Transaction.transaction_date.desc(), Transaction.id.desc()
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": transactions,
        "page": page,
        "page_size": page_size,
        "total_items": total_items,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": total_items > 0 and page > 1,
    }


@app.get(
    "/businesses/{business_id}/summary",
    response_model=BusinessSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a business financial summary",
    description="Returns Decimal-safe income, expense, net cash flow, and transaction count for an owned business.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_404_NOT_FOUND: error_response("Business not found."),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "Dates must be valid and start_date must not be later than end_date."
        ),
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            "The summary could not be retrieved."
        ),
    },
)
def business_summary(
    business_id: int,
    start_date: date | None = Query(
        default=None,
        description="Inclusive lower transaction-date bound in YYYY-MM-DD format.",
    ),
    end_date: date | None = Query(
        default=None,
        description="Inclusive upper transaction-date bound in YYYY-MM-DD format.",
    ),
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date must be on or before end_date",
        )

    amounts_by_type = db.query(Transaction.transaction_type, Transaction.amount).filter(
        Transaction.business_id == business.id
    )
    if start_date is not None:
        amounts_by_type = amounts_by_type.filter(
            Transaction.transaction_date >= start_date
        )
    if end_date is not None:
        amounts_by_type = amounts_by_type.filter(
            Transaction.transaction_date <= end_date
        )
    total_income = Decimal("0")
    total_expenses = Decimal("0")
    transaction_count = 0

    for transaction_type, amount in amounts_by_type:
        transaction_count += 1
        decimal_amount = amount
        if transaction_type == "income":
            total_income += decimal_amount
        else:
            total_expenses += decimal_amount

    net_cash_flow = total_income - total_expenses
    return {
        "total_income": money_to_string(total_income),
        "total_expenses": money_to_string(total_expenses),
        "net_cash_flow": money_to_string(net_cash_flow),
        "transaction_count": transaction_count,
    }


@app.get(
    "/businesses/{business_id}/category-summary",
    response_model=CategorySummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a category financial summary",
    description="Groups an owned business's transactions by category, using Uncategorized for null categories.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_404_NOT_FOUND: error_response("Business not found."),
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            "The summary could not be retrieved."
        ),
    },
)
def business_category_summary(
    business_id: int,
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    transactions = db.query(
        Transaction.category,
        Transaction.transaction_type,
        Transaction.amount,
    ).filter(Transaction.business_id == business.id)

    category_totals = {}
    for category, transaction_type, amount in transactions:
        totals = category_totals.setdefault(
            category,
            {
                "total_income": Decimal("0"),
                "total_expenses": Decimal("0"),
                "transaction_count": 0,
            },
        )
        if transaction_type == "income":
            totals["total_income"] += amount
        else:
            totals["total_expenses"] += amount
        totals["transaction_count"] += 1

    category_summaries = []
    for category in sorted(category_totals, key=lambda value: value or "Uncategorized"):
        totals = category_totals[category]
        category_summaries.append(
            {
                "category": category if category is not None else "Uncategorized",
                "total_income": money_to_string(totals["total_income"]),
                "total_expenses": money_to_string(totals["total_expenses"]),
                "net_cash_flow": money_to_string(
                    totals["total_income"] - totals["total_expenses"]
                ),
                "transaction_count": totals["transaction_count"],
            }
        )

    return {"category_summaries": category_summaries}


@app.get(
    "/businesses/{business_id}/monthly-summary",
    response_model=MonthlySummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a monthly financial summary",
    description="Groups an owned business's transactions by calendar month in chronological order.",
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "A valid bearer token is required."
        ),
        status.HTTP_404_NOT_FOUND: error_response("Business not found."),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "Dates must be valid and start_date must not be later than end_date."
        ),
        status.HTTP_500_INTERNAL_SERVER_ERROR: error_response(
            "The summary could not be retrieved."
        ),
    },
)
def business_monthly_summary(
    business_id: int,
    start_date: date | None = Query(
        default=None,
        description="Inclusive lower transaction-date bound in YYYY-MM-DD format.",
    ),
    end_date: date | None = Query(
        default=None,
        description="Inclusive upper transaction-date bound in YYYY-MM-DD format.",
    ),
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date must be on or before end_date",
        )

    transactions = db.query(
        Transaction.transaction_date,
        Transaction.transaction_type,
        Transaction.amount,
    ).filter(Transaction.business_id == business.id)
    if start_date is not None:
        transactions = transactions.filter(Transaction.transaction_date >= start_date)
    if end_date is not None:
        transactions = transactions.filter(Transaction.transaction_date <= end_date)

    monthly_totals = {}
    for transaction_date, transaction_type, amount in transactions:
        month = transaction_date.strftime("%Y-%m")
        totals = monthly_totals.setdefault(
            month,
            {
                "total_income": Decimal("0"),
                "total_expenses": Decimal("0"),
                "transaction_count": 0,
            },
        )
        if transaction_type == "income":
            totals["total_income"] += amount
        else:
            totals["total_expenses"] += amount
        totals["transaction_count"] += 1

    monthly_summaries = []
    for month in sorted(monthly_totals):
        totals = monthly_totals[month]
        monthly_summaries.append(
            {
                "month": month,
                "total_income": money_to_string(totals["total_income"]),
                "total_expenses": money_to_string(totals["total_expenses"]),
                "net_cash_flow": money_to_string(
                    totals["total_income"] - totals["total_expenses"]
                ),
                "transaction_count": totals["transaction_count"],
            }
        )

    return {"monthly_summaries": monthly_summaries}


def business_to_dict(business: Business):
    return {
        "id": business.id,
        "business_name": business.business_name,
        "owner_name": business.owner_name,
        "business_type": business.business_type,
        "monthly_revenue": business.monthly_revenue,
    }


def transaction_to_dict(transaction: Transaction):
    return {
        "id": transaction.id,
        "business_id": transaction.business_id,
        "transaction_date": transaction.transaction_date.isoformat(),
        "description": transaction.description,
        "amount": money_to_string(transaction.amount),
        "transaction_type": transaction.transaction_type,
        "category": transaction.category,
        "created_at": transaction.created_at.isoformat(),
    }


def money_to_string(amount: Decimal) -> str:
    """Render a fixed-scale Decimal without converting it through float."""
    return format(amount, ".4f")
