from pathlib import Path
from decimal import Decimal
from io import StringIO

from alembic import command
from alembic.config import Config
from sqlalchemy import Float, create_engine, inspect, select, text

from backend.app.models import Transaction


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "20261203_0001"
OWNERSHIP_REVISION = "20261203_0002"


def test_ownership_migration_preserves_existing_business_and_transaction_data(
    tmp_path, monkeypatch
):
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    def upgrade(revision):
        engine = create_engine(database_url)
        try:
            with engine.connect() as connection:
                config = Config(str(PROJECT_ROOT / "alembic.ini"))
                config.attributes["connection"] = connection
                command.upgrade(config, revision)
        finally:
            engine.dispose()

    def downgrade(revision):
        engine = create_engine(database_url)
        try:
            with engine.connect() as connection:
                config = Config(str(PROJECT_ROOT / "alembic.ini"))
                config.attributes["connection"] = connection
                command.downgrade(config, revision)
        finally:
            engine.dispose()

    upgrade(BASELINE_REVISION)
    existing_engine = create_engine(database_url)
    with existing_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO businesses "
                "(id, business_name, owner_name, business_type, monthly_revenue) "
                "VALUES (34, 'Existing Shop', 'Existing Contact', 'Retail', 950.0)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO transactions "
                "(id, business_id, transaction_date, description, amount, "
                "transaction_type, category) "
                "VALUES (56, 34, '2026-12-01', 'Existing sale', 25.123456, 'income', NULL)"
            )
        )
    existing_engine.dispose()

    upgrade("head")

    migrated_engine = create_engine(database_url)
    inspector = inspect(migrated_engine)
    business_columns = {column["name"]: column for column in inspector.get_columns("businesses")}
    assert business_columns["owner_id"]["nullable"] is True
    amount_column = {
        column["name"]: column for column in inspector.get_columns("transactions")
    }["amount"]
    assert amount_column["type"].precision == 18
    assert amount_column["type"].scale == 4
    with migrated_engine.connect() as connection:
        business = connection.execute(
            text("SELECT id, business_name, owner_name, owner_id FROM businesses WHERE id = 34")
        ).one()
        transaction = connection.execute(
            select(
                Transaction.id,
                Transaction.business_id,
                Transaction.description,
                Transaction.amount,
            ).where(Transaction.id == 56)
        ).one()

    assert business == (34, "Existing Shop", "Existing Contact", None)
    assert transaction == (56, 34, "Existing sale", Decimal("25.1235"))
    assert "users" in inspector.get_table_names()
    migrated_engine.dispose()

    downgrade(OWNERSHIP_REVISION)
    downgraded_engine = create_engine(database_url)
    downgraded_type = {
        column["name"]: column
        for column in inspect(downgraded_engine).get_columns("transactions")
    }["amount"]["type"]
    assert isinstance(downgraded_type, Float)
    with downgraded_engine.connect() as connection:
        downgraded_amount = connection.execute(
            text("SELECT amount FROM transactions WHERE id = 56")
        ).scalar_one()
    assert downgraded_amount == 25.123456
    downgraded_engine.dispose()


def test_numeric_migration_generates_postgresql_rounding_conversion(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://migration-test@localhost:5432/khatabridge",
    )
    output = StringIO()
    config = Config(str(PROJECT_ROOT / "alembic.ini"), output_buffer=output)

    command.upgrade(config, "head", sql=True)

    migration_sql = output.getvalue()
    assert "round(amount::numeric, 4)" in migration_sql
    assert "NUMERIC(18, 4)" in migration_sql
