import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pwdlib import PasswordHash
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.exc import IntegrityError


DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL must be set to a PostgreSQL connection URL")

JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY")
if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY must be set to sign access tokens")

try:
    ACCESS_TOKEN_EXPIRE_MINUTES = int(
        os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    )
except ValueError as exc:
    raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be a positive integer") from exc
if ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
    raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be a positive integer")

JWT_ALGORITHM = "HS256"
password_hasher = PasswordHash.recommended()
bearer_scheme = HTTPBearer(auto_error=False)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("login_identifier", name="uq_users_login_identifier"),
    )

    id = mapped_column(Integer, primary_key=True, index=True)
    login_identifier = mapped_column(String(255), nullable=False)
    password_hash = mapped_column(String(255), nullable=False)
    businesses = relationship("Business", back_populates="owner")


class Business(Base):
    __tablename__ = "businesses"

    id = mapped_column(Integer, primary_key=True, index=True)
    business_name = mapped_column(String, nullable=False)
    owner_name = mapped_column(String, nullable=False)
    business_type = mapped_column(String, nullable=False)
    monthly_revenue = mapped_column(Float, nullable=False)
    owner_id = mapped_column(
        ForeignKey("users.id", name="fk_businesses_owner_id_users"),
        nullable=True,
        index=True,
    )
    owner = relationship("User", back_populates="businesses")


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "transaction_type IN ('income', 'expense')",
            name="ck_transactions_transaction_type",
        ),
    )

    id = mapped_column(Integer, primary_key=True, index=True)
    business_id = mapped_column(ForeignKey("businesses.id"), nullable=False, index=True)
    transaction_date = mapped_column(Date, nullable=False)
    description = mapped_column(String, nullable=False)
    amount = mapped_column(Float, nullable=False)
    transaction_type = mapped_column(String, nullable=False)
    category = mapped_column(String, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


app = FastAPI(title="KhataBridge API")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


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
    amount: float = Field(gt=0)
    transaction_type: Literal["income", "expense"]
    category: str | None = Field(default=None, min_length=1)


class AuthCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login_identifier: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=1024)

    @field_validator("login_identifier", mode="before")
    @classmethod
    def trim_login_identifier(cls, value):
        return value.strip() if isinstance(value, str) else value


@app.get("/")
def root():
    return {"message": "Welcome to KhataBridge"}


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(credentials: AuthCredentials, db: Session = Depends(get_db)):
    user = User(
        login_identifier=credentials.login_identifier,
        password_hash=password_hasher.hash(credentials.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Login identifier already registered",
        ) from None
    db.refresh(user)
    return {"id": user.id, "login_identifier": user.login_identifier}


@app.post("/auth/login")
def login(credentials: AuthCredentials, db: Session = Depends(get_db)):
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
        raise HTTPException(status_code=404, detail="Business not found")
    return business


@app.post("/businesses")
def create_business(
    profile: BusinessProfile,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    business = Business(**profile.model_dump(), owner_id=current_user.id)
    db.add(business)
    db.commit()
    db.refresh(business)
    return {"message": "Business profile received", "business": business_to_dict(business)}


@app.get("/businesses/{business_id}")
def get_business(business: Business = Depends(get_owned_business)):
    return {"business": business_to_dict(business)}


@app.post("/businesses/{business_id}/transactions")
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
    db.commit()
    db.refresh(transaction)
    return {"transaction": transaction_to_dict(transaction)}


@app.get("/businesses/{business_id}/transactions")
def list_transactions(
    business_id: int,
    category: str | None = None,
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
    transactions = transactions_query.order_by(
        Transaction.transaction_date.desc(), Transaction.id.desc()
    ).all()
    return {"transactions": [transaction_to_dict(item) for item in transactions]}


@app.get("/businesses/{business_id}/summary")
def business_summary(
    business_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=422,
            detail="start_date must be on or before end_date",
        )

    amounts_by_type = db.query(Transaction.transaction_type, Transaction.amount).filter(
        Transaction.business_id == business.id
    )
    if start_date is not None:
        amounts_by_type = amounts_by_type.filter(Transaction.transaction_date >= start_date)
    if end_date is not None:
        amounts_by_type = amounts_by_type.filter(Transaction.transaction_date <= end_date)
    total_income = Decimal("0")
    total_expenses = Decimal("0")
    transaction_count = 0

    for transaction_type, amount in amounts_by_type:
        transaction_count += 1
        decimal_amount = Decimal(str(amount))
        if transaction_type == "income":
            total_income += decimal_amount
        else:
            total_expenses += decimal_amount

    net_cash_flow = total_income - total_expenses
    return {
        "total_income": format(total_income, "f"),
        "total_expenses": format(total_expenses, "f"),
        "net_cash_flow": format(net_cash_flow, "f"),
        "transaction_count": transaction_count,
    }


@app.get("/businesses/{business_id}/category-summary")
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
            totals["total_income"] += Decimal(str(amount))
        else:
            totals["total_expenses"] += Decimal(str(amount))
        totals["transaction_count"] += 1

    category_summaries = []
    for category in sorted(category_totals, key=lambda value: value or "Uncategorized"):
        totals = category_totals[category]
        category_summaries.append(
            {
                "category": category if category is not None else "Uncategorized",
                "total_income": format(totals["total_income"], "f"),
                "total_expenses": format(totals["total_expenses"], "f"),
                "net_cash_flow": format(
                    totals["total_income"] - totals["total_expenses"], "f"
                ),
                "transaction_count": totals["transaction_count"],
            }
        )

    return {"category_summaries": category_summaries}


@app.get("/businesses/{business_id}/monthly-summary")
def business_monthly_summary(
    business_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
    business: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
):
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=422,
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
            totals["total_income"] += Decimal(str(amount))
        else:
            totals["total_expenses"] += Decimal(str(amount))
        totals["transaction_count"] += 1

    monthly_summaries = []
    for month in sorted(monthly_totals):
        totals = monthly_totals[month]
        monthly_summaries.append(
            {
                "month": month,
                "total_income": format(totals["total_income"], "f"),
                "total_expenses": format(totals["total_expenses"], "f"),
                "net_cash_flow": format(
                    totals["total_income"] - totals["total_expenses"], "f"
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
        "amount": transaction.amount,
        "transaction_type": transaction.transaction_type,
        "category": transaction.category,
        "created_at": transaction.created_at.isoformat(),
    }
