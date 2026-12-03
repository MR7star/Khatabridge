from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, mapped_column, relationship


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
    amount = mapped_column(Numeric(18, 4), nullable=False)
    transaction_type = mapped_column(String, nullable=False)
    category = mapped_column(String, nullable=True)
    created_at = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
