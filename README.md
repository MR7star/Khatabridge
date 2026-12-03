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

Authentication rate limits use Redis shared across app workers. Set
`RATE_LIMIT_STORAGE_URL` to a Redis URL before starting the app. Defaults are
5 login attempts per identifier per 15 minutes, 30 login attempts per IP per
15 minutes, and 5 registrations per IP per hour. These are configurable with
`LOGIN_LIMIT_PER_IDENTIFIER`, `LOGIN_LIMIT_PER_IP`,
`LOGIN_LIMIT_WINDOW_SECONDS`, `REGISTRATION_LIMIT_PER_IP`, and
`REGISTRATION_LIMIT_WINDOW_SECONDS`.

Request bodies are limited to 1 MiB by default. Set
`MAX_REQUEST_BODY_BYTES` to a positive byte count to change the limit. CORS is
disabled by default; set `CORS_ALLOWED_ORIGINS` to a comma-separated list of
exact React frontend origins, such as `http://localhost:5173`. Credentials are
disabled by default and can be enabled with `CORS_ALLOW_CREDENTIALS=true` only
when cookie-based browser credentials are needed. Wildcard origins are rejected
when credentials are enabled. The API permits only GET/POST requests and the
Authorization and Content-Type request headers through CORS.

The API adds `X-Content-Type-Options`, `Referrer-Policy`, and `X-Frame-Options`
headers. HSTS is intentionally not enabled in the app because local development
uses HTTP; enable HSTS at the HTTPS production proxy or hosting layer after TLS
is configured.

`GET /health/live` is a lightweight process liveness check. The existing
`GET /health` response remains available for compatibility. `GET /health/ready`
checks PostgreSQL and Redis and returns `503` with per-dependency status when
either is unavailable. The process can start while a dependency is down so that
liveness remains available; readiness remains false until both checks succeed.

The API documents explicit Pydantic response contracts in Swagger (`/docs`).
Registration and login are public; business creation, retrieval, transaction,
and summary routes require a bearer access token and enforce business ownership.
Creation endpoints return `201`; reads return `200`. Validation, authentication,
rate-limit, not-found, and handled database failures use documented error
responses. Transaction amounts and financial summaries are decimal strings
with four fractional digits, for example `"125.5000"`.

The JWT secret must be a randomly generated value of at least 32 bytes; the
placeholder in `.env.example` is intentionally rejected. Generate one with
`python -c "import secrets; print(secrets.token_urlsafe(32))"`. Configure Redis
with `redis://` for a trusted local/private network or `rediss://` when TLS is
required. Redis must be reachable at app startup; there is no in-memory fallback.

For secret rotation, generate a new value and update `JWT_SECRET_KEY` on every
worker in one coordinated deployment (drain or pause requests during the
rollout). Access tokens signed with the old key immediately stop validating
after a worker uses the new key, so users will need to log in again. This app
does not keep an old-key verification window or token revocation list.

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
`TEST_DATABASE_URL` to a separate database whose name clearly includes `test`,
such as `khatabridge_test`. Keep `DATABASE_URL` set to the application database:
the test fixture checks the server-reported identities of both connections and
refuses to reset tables if the test database is the application database or if
either identity cannot be verified. It then clears only the dedicated test
database before each test.

```powershell
python -m pytest
```

Transaction amounts use PostgreSQL `NUMERIC(18, 4)`: up to 14 integer digits
and 4 fractional digits. API amounts are returned as decimal strings. The new
Alembic revision converts existing floating-point amounts by casting to
`NUMERIC` and rounding to 4 fractional digits; this preserves transaction rows
but may round legacy values. Back up the database, inspect the data, then apply
the migration manually with `alembic upgrade head`. Downgrading converts values
back to floating point and cannot restore precision discarded by the upgrade.

## Transaction List Pagination

`GET /businesses/{business_id}/transactions` returns paginated results. The
`page` parameter is one-based and defaults to `1`; `page_size` defaults to `20`
and accepts values from `1` through `100`. Category filtering is applied before
the count and page are calculated. Results remain ordered by transaction date
descending, then ID descending for deterministic ties. Business ownership is
checked before listing any page.

The response previously used a `{ "transactions": [...] }` wrapper. It now uses
this paginated shape, which is a response-contract change:

```json
{
  "items": [
    {
      "id": 42,
      "business_id": 7,
      "transaction_date": "2026-12-01",
      "description": "Daily sale",
      "amount": "125.5000",
      "transaction_type": "income",
      "category": "Sales",
      "created_at": "2026-12-01T10:00:00"
    }
  ],
  "page": 1,
  "page_size": 20,
  "total_items": 1,
  "total_pages": 1,
  "has_next": false,
  "has_previous": false
}
```

For example, request the second page of 10 matching transactions with
`GET /businesses/7/transactions?category=Sales&page=2&page_size=10`. Category
and monthly summary endpoints remain aggregate reports and retain their current
response structures; they are not paginated.
