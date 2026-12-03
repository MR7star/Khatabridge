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

## API Reference

The interactive OpenAPI UI is available at `/docs`. Registration and login are
public. All business creation and business-ID routes require
`Authorization: Bearer <access_token>`. A valid token identifies the user;
business-ID routes return the same `404 Business not found` response for an
unknown business and a business owned by someone else. JSON validation errors
use FastAPI's `422` response format. Request bodies are limited to 1 MiB by
default (`413` if exceeded).

| Method and path | Authentication | Request | Success | Documented errors |
|---|---|---|---|---|
| `GET /` | Public | None | `200` `{"message":"Welcome to KhataBridge"}` | None declared |
| `GET /health` | Public | None | `200` `{"status":"healthy"}` | None declared |
| `GET /health/live` | Public | None | `200` `{"status":"alive"}` | None declared |
| `GET /health/ready` | Public | None | `200` readiness and dependency statuses | `503` dependency unavailable |
| `POST /auth/register` | Public | `login_identifier`, `password` | `201` user ID and login identifier | `409`, `413`, `422`, `429`, `500` |
| `POST /auth/login` | Public | `login_identifier`, `password` | `200` bearer token and expiry | `401`, `422`, `429` |
| `POST /businesses` | Bearer | Business profile JSON | `201` message and saved business | `401`, `413`, `422`, `500` |
| `GET /businesses/{business_id}` | Bearer; owner only | Path business ID | `200` business profile | `401`, `404` |
| `POST /businesses/{business_id}/transactions` | Bearer; owner only | Transaction JSON | `201` saved transaction | `401`, `404`, `413`, `422`, `500` |
| `GET /businesses/{business_id}/transactions` | Bearer; owner only | `page`, `page_size`, optional `category` | `200` paginated transactions | `401`, `404`, `422` |
| `GET /businesses/{business_id}/summary` | Bearer; owner only | Optional `start_date`, `end_date` | `200` income, expenses, net flow, count | `401`, `404`, `422`, `500` |
| `GET /businesses/{business_id}/category-summary` | Bearer; owner only | None | `200` category totals | `401`, `404`, `500` |
| `GET /businesses/{business_id}/monthly-summary` | Bearer; owner only | Optional `start_date`, `end_date` | `200` monthly totals | `401`, `404`, `422`, `500` |

Registration and login accept the same credential fields. `login_identifier`
is trimmed and must contain 1–255 characters. `password` must contain 12–128
characters and cannot consist only of whitespace. Duplicate registration
returns `409`; failed login returns `401` without distinguishing unknown
accounts from incorrect passwords. Login and registration may return `429`
with `Retry-After` when their Redis-backed limits are exceeded.

Business creation accepts `business_name`, `owner_name`, `business_type`, and
`monthly_revenue`. The three names must be non-empty after trimming;
`monthly_revenue` must be nonnegative. Ownership is assigned from the bearer
identity and is not accepted from the request.

```http
POST /businesses
Authorization: Bearer <access_token>
Content-Type: application/json
```

```json
{
  "business_name": "Corner Shop",
  "owner_name": "Asha",
  "business_type": "Retail",
  "monthly_revenue": 12000
}
```

```json
{
  "message": "Business profile received",
  "business": {
    "id": 7,
    "business_name": "Corner Shop",
    "owner_name": "Asha",
    "business_type": "Retail",
    "monthly_revenue": "12000.0000"
  }
}
```

Transaction creation accepts an ISO date, nonblank description, positive
finite amount with at most four fractional digits, `transaction_type` equal to
`income` or `expense`, and optional category (string or null; blank strings are
rejected). Amounts accept JSON numbers or decimal strings. For example:

```http
POST /businesses/7/transactions
Authorization: Bearer <access_token>
Content-Type: application/json
```

```json
{
  "transaction_date": "2026-12-01",
  "description": "Daily sale",
  "amount": "125.5000",
  "transaction_type": "income",
  "category": "Sales"
}
```

The `201` response wraps the saved record in `transaction`, with `id`,
`business_id`, `transaction_date`, `description`, `amount`,
`transaction_type`, `category`, and `created_at`. Monetary transaction and
summary values are strings formatted to four fractional digits (for example,
`"125.5000"`).

For summary requests, `start_date` and `end_date` use `YYYY-MM-DD`; either may
be supplied alone, and both bounds are inclusive. A start date after the end
date returns `422`. A period with no transactions returns zero totals and a
zero count. Monthly summary groups transactions by calendar month oldest first;
category summary labels null categories `Uncategorized`.

```http
GET /businesses/7/transactions?category=Sales&page=2&page_size=10
Authorization: Bearer <access_token>
```

Pagination uses one-based `page` (default `1`) and `page_size` (default `20`,
maximum `100`). Category matching is exact after trimming the query value and
is applied before counting and paging. The response fields are `items`,
`page`, `page_size`, `total_items`, `total_pages`, `has_next`, and
`has_previous`.

`GET /health` remains a compatibility response. `/health/live` checks only
that the process is running and does not query dependencies. `/health/ready`
checks PostgreSQL with `SELECT 1` and Redis with `PING`; it returns `200` only
when both are available, otherwise `503` with `status: "not_ready"` and each
dependency marked `available` or `unavailable`. These health routes are public.

### Business monthly revenue precision

`Business.monthly_revenue` is currently stored as SQLAlchemy `Float` and
accepted by the profile request as a nonnegative number. The public response
serializes it as a four-decimal string. It is profile data and is not used in
transaction summary calculations, which aggregate transaction rows stored as
PostgreSQL `NUMERIC(18,4)`. Float storage can introduce binary rounding before
response formatting; formatting to four places cannot recover precision lost
at storage time. A future separate migration should move this field to an
agreed `NUMERIC(p,s)` after deciding appropriate integer capacity and decimal
scale. The migration must define how legacy floats are rounded to that scale;
existing values may change at the chosen rounding boundary. No model or
database change is made by this API contract audit.
