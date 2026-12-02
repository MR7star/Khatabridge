from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "20261203_0001"


def test_ownership_migration_preserves_existing_business_and_transaction_data(
    tmp_path, monkeypatch
):
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))

    command.upgrade(config, BASELINE_REVISION)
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
                "VALUES (56, 34, '2026-12-01', 'Existing sale', 25.0, 'income', NULL)"
            )
        )
    existing_engine.dispose()

    command.upgrade(config, "head")

    migrated_engine = create_engine(database_url)
    inspector = inspect(migrated_engine)
    business_columns = {column["name"]: column for column in inspector.get_columns("businesses")}
    assert business_columns["owner_id"]["nullable"] is True
    with migrated_engine.connect() as connection:
        business = connection.execute(
            text("SELECT id, business_name, owner_name, owner_id FROM businesses WHERE id = 34")
        ).one()
        transaction = connection.execute(
            text(
                "SELECT id, business_id, description, amount "
                "FROM transactions WHERE id = 56"
            )
        ).one()

    assert business == (34, "Existing Shop", "Existing Contact", None)
    assert transaction == (56, 34, "Existing sale", 25.0)
    assert "users" in inspector.get_table_names()
    migrated_engine.dispose()
