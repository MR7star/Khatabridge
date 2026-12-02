# KhataBridge

AI-powered financial onboarding and credit readiness platform.

## Objective

Convert informal micro-business financial records into
structured financial information for credit assessment.

## Technology Stack

- Frontend: React + TypeScript
- Backend: Python + FastAPI
- Database: PostgreSQL

## Development Status

Phase 1: Foundations and architecture.

## Local PostgreSQL Setup

Install the Python dependencies with `python -m pip install -r requirements-dev.txt`.
Create a local PostgreSQL database named `khatabridge`, then set `DATABASE_URL`
before running migrations or starting the app. Database tables are managed with
Alembic migrations rather than created automatically by the app.

The expected SQLAlchemy URL format is
`postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE`. See `.env.example` for
placeholders. The app also requires `JWT_SECRET_KEY` and accepts
`ACCESS_TOKEN_EXPIRE_MINUTES` (default `30`). It does not load `.env` files
automatically.

In PowerShell, set the development URL and start the app from the project root:

```powershell
$env:DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/khatabridge"
$env:JWT_SECRET_KEY = "<your-generated-secret>"
$env:ACCESS_TOKEN_EXPIRE_MINUTES = "30"
alembic upgrade head
python -m uvicorn backend.app.main:app --reload
```

Generate `JWT_SECRET_KEY` locally with
`python -c "import secrets; print(secrets.token_urlsafe(32))"`. Never commit or
log the generated value.

For a database that already has the current KhataBridge tables, back it up and
confirm it matches the baseline schema (including `transactions.category`).
Then record that existing schema and apply the ownership migration:

```powershell
alembic stamp 20261203_0001
alembic upgrade head
```

The ownership migration creates `users` and adds a nullable `businesses.owner_id`.
It leaves existing businesses and transactions intact and leaves every existing
business unassigned. After a rightful user account has been created, assign each
business explicitly in PostgreSQL, for example:

```sql
UPDATE businesses SET owner_id = 12 WHERE id = 34;
```

Tests use a temporary SQLite database by default and do not connect to
`DATABASE_URL`. To run them against a dedicated PostgreSQL test database, set
`TEST_DATABASE_URL`; the test fixture clears the test tables before each test.

```powershell
python -m pytest
```
