# KhataBridge

**A financial onboarding API for informal micro-businesses.**

KhataBridge helps structure basic business and transaction records so owners can better understand cash flow and prepare financial information. The current implementation is a FastAPI backend. React frontend integration is planned and is not yet complete.

## Contents

- [Project overview](#project-overview)
- [Features and status](#features-and-status)
- [Technology](#technology)
- [Architecture](#architecture)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Database design](#database-design)
- [Security](#security)
- [Testing](#testing)
- [Implementation status and roadmap](#implementation-status-and-roadmap)
- [Contributing](#contributing)
- [License](#license)

## Project overview

Many informal businesses keep financial information in notebooks, messages, or memory. That makes it difficult to see income and expenses clearly or prepare records for a financial provider.

KhataBridge provides backend APIs for account identity, business profiles, manual transaction recording, and basic financial summaries. The platform is designed for micro-business owners and developers building financial onboarding tools.

## Features and status

### Implemented

- User registration and login with Argon2 password hashing and short-lived JWT bearer tokens.
- Business profiles owned by the authenticated user.
- Manual income and expense transactions with optional categories.
- Transaction listing with exact category filtering and pagination.
- Business, category, and monthly financial summaries.
- Inclusive date filters for business and monthly summaries.
- Transaction amounts stored as PostgreSQL NUMERIC(18,4) and calculated with Python Decimal.
- Redis-backed shared rate limits for login and registration.
- Liveness and PostgreSQL/Redis readiness checks.
- Request body size limits, configurable CORS, and baseline security headers.

### Planned or not implemented

- React frontend integration.
- OCR or automated transaction capture.
- AI categorization, forecasting, or credit decisions.
- Logout and token revocation.
- Public deployment.

These are not implemented features of the current backend.

## Technology

| Area | Technology | Role |
|---|---|---|
| API | FastAPI | Defines HTTP routes, validation, and OpenAPI documentation. |
| Schemas | Pydantic | Validates request data and shapes responses. |
| Database | PostgreSQL (`khatabridge`) | Stores users, businesses, and transactions. |
| ORM | SQLAlchemy | Maps Python models to relational tables and queries. |
| Migrations | Alembic | Applies versioned database schema changes. |
| Financial transactions | PostgreSQL NUMERIC(18,4), Python Decimal | Stores and calculates transaction money without binary float arithmetic. |
| Authentication | JWT, Argon2 | Signs bearer tokens and hashes passwords. |
| Shared rate limits | Redis | Shares login and registration counters between app workers. |
| Tests | pytest, FastAPI TestClient | Exercises API, security, persistence, and migrations. |

`Business.monthly_revenue` is an exception: it remains a SQLAlchemy Float. It is profile information and is not used in transaction summaries. See [Database design](#database-design).

## Architecture

```mermaid
flowchart LR
    Client[API client or future React app] -->|HTTP and bearer token| API[FastAPI]
    API --> Auth[JWT identity and ownership checks]
    API --> ORM[SQLAlchemy]
    Auth --> ORM
    ORM --> DB[(PostgreSQL khatabridge)]
    API -->|Shared rate-limit counters| Redis[(Redis)]
    Alembic[Alembic migrations] -->|Versioned schema changes| DB
```

FastAPI handles requests and validation. Authentication identifies the caller; ownership checks restrict business records to that user. SQLAlchemy reads and writes PostgreSQL. Redis stores rate-limit counters shared by workers. Alembic manages schema changes separately from app startup.

## Project structure

```text
.
├── backend/
│   └── app/
│       ├── database.py       # PostgreSQL URL validation and test database safeguards
│       ├── http_security.py  # Request size, CORS, and security headers
│       ├── main.py           # FastAPI app, dependencies, and routes
│       ├── models.py         # SQLAlchemy User, Business, Transaction models
│       └── schemas.py        # Public response schemas and serialization
├── migrations/
│   ├── env.py                # Alembic configuration
│   └── versions/             # Versioned schema migrations
├── tests/                    # API, security, database, and migration tests
├── .env.example              # Placeholder configuration; not loaded automatically
├── alembic.ini               # Alembic settings
└── requirements-dev.txt      # Runtime and development/test dependencies
```

## Getting started

The application uses PostgreSQL and Redis. SQLite is only a default test database.

### Prerequisites

Install Python, PostgreSQL, and Redis. Create a PostgreSQL database named `khatabridge`.

### Install dependencies

From the project root in Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

### Configure services and environment

The app does not load `.env` files automatically. Set configuration in the active PowerShell session or your process manager. Use your local PostgreSQL credentials in place of the placeholders; never commit real credentials.

```powershell
$env:DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/khatabridge"
$env:JWT_SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(32))")
$env:RATE_LIMIT_STORAGE_URL = "redis://localhost:6379/1"
```

The secret command creates a random JWT signing key. Redis must be reachable; rate limits do not fall back to in-memory storage.

### Apply migrations and start the API

```powershell
alembic upgrade head
python -m uvicorn backend.app.main:app --reload
```

Open Swagger at `http://127.0.0.1:8000/docs`. The application does not create or alter tables at startup; Alembic manages schema changes.

For an existing database, first back it up and verify its schema against the migration baseline before stamping or upgrading. Do not stamp an unknown schema. See the migration history and existing setup notes before adopting an existing database.

## Configuration

`.env.example` contains placeholders only and is not automatically loaded.

| Variable | Required | Purpose and example |
|---|---:|---|
| `DATABASE_URL` | Yes | PostgreSQL application URL, e.g. `postgresql+psycopg://USER:PASSWORD@HOST:5432/khatabridge`. The application accepts PostgreSQL with psycopg and the `khatabridge` database. |
| `JWT_SECRET_KEY` | Yes | Random signing secret of at least 32 bytes. Generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | Access token lifetime; default `30`. |
| `RATE_LIMIT_STORAGE_URL` | Yes | Redis URL, e.g. `redis://localhost:6379/1` or a TLS `rediss://` URL. |
| `LOGIN_LIMIT_PER_IDENTIFIER` | No | Login attempts per identifier and window; default `5`. |
| `LOGIN_LIMIT_PER_IP` | No | Login attempts per IP and window; default `30`. |
| `LOGIN_LIMIT_WINDOW_SECONDS` | No | Login rate-limit window; default `900`. |
| `REGISTRATION_LIMIT_PER_IP` | No | Registration attempts per IP and window; default `5`. |
| `REGISTRATION_LIMIT_WINDOW_SECONDS` | No | Registration window; default `3600`. |
| `MAX_REQUEST_BODY_BYTES` | No | Maximum request body bytes; default `1048576` (1 MiB). |
| `CORS_ALLOWED_ORIGINS` | No | Comma-separated exact origins. Empty disables CORS. |
| `CORS_ALLOW_CREDENTIALS` | No | CORS credentials toggle; default `false`. Wildcard origins cannot be combined with credentials. |
| `TEST_DATABASE_URL` | No | Dedicated PostgreSQL test URL. If omitted, tests use temporary SQLite databases. |

When configuring PostgreSQL tests, keep `DATABASE_URL` set to the application database and point `TEST_DATABASE_URL` at a dedicated database with `test` in its name. Test fixtures verify actual server-reported identities and refuse destructive setup if the test database is the application database or its identity cannot be verified.

## API reference

All routes are rooted at `/`. Registration and login are public. Business creation and business-specific routes require `Authorization: Bearer <access_token>`. Business ownership is checked before profile or transaction data is accessed. Unknown and non-owned business IDs return the same 404 response.

### General and health

| Method and path | Auth | Description | Success |
|---|---|---|---|
| `GET /` | Public | Welcome message. | `200` `{"message":"Welcome to KhataBridge"}` |
| `GET /health` | Public | Compatibility health response. | `200` `{"status":"healthy"}` |
| `GET /health/live` | Public | Process liveness; does not contact dependencies. | `200` `{"status":"alive"}` |
| `GET /health/ready` | Public | Checks PostgreSQL with `SELECT 1` and Redis with `PING`. | `200` when both are available; otherwise `503` with dependency states. |

### Authentication

Registration and login accept `login_identifier` (trimmed, 1–255 characters) and `password` (12–128 characters, not whitespace-only). Passwords are hashed; the hash is never returned.

```http
POST /auth/register
Content-Type: application/json
```

```json
{"login_identifier":"owner@example.test","password":"a-long-example-password"}
```

Success `201`: `{"id":1,"login_identifier":"owner@example.test"}`. Errors: `409` duplicate identifier, `413` oversized body, `422` validation, `429` rate limit (includes `Retry-After`), and generic `500` database failure.

```http
POST /auth/login
Content-Type: application/json
```

Use the same JSON fields. Success `200` response shape: `{"access_token":"<signed-token>","token_type":"bearer","expires_in":1800}`. Errors: `401` invalid credentials, `422` validation, `429` rate limit with `Retry-After`.

Send the returned token with protected requests:

```http
Authorization: Bearer <access_token>
```

### Business management

Create a business with `business_name`, `owner_name`, `business_type`, and nonnegative `monthly_revenue`. The three names are trimmed and cannot be empty. Ownership is set by the server, not by a request field.

```http
POST /businesses
Authorization: Bearer <access_token>
Content-Type: application/json
```

```json
{"business_name":"Corner Shop","owner_name":"Asha","business_type":"Retail","monthly_revenue":12000}
```

Success `201`:

```json
{"message":"Business profile received","business":{"id":7,"business_name":"Corner Shop","owner_name":"Asha","business_type":"Retail","monthly_revenue":"12000.0000"}}
```

Errors: `401`, `413`, `422`, `500`.

Read an owned profile with `GET /businesses/{business_id}`. Success `200` is `{"business":{"id":7,"business_name":"Corner Shop","owner_name":"Asha","business_type":"Retail","monthly_revenue":"12000.0000"}}`. Errors: `401` missing/invalid token, `404` absent or non-owned business.

### Document upload

`POST /businesses/{business_id}/documents` requires a bearer token and an owned business. Send one `multipart/form-data` file in the `file` field. The file must be a PDF, JPG, JPEG, or PNG and can be at most 10 MiB (10,485,760 bytes).

```powershell
curl.exe -H "Authorization: Bearer $token" -F "file=@receipt.pdf" http://127.0.0.1:8000/businesses/7/documents
```

Successful uploads return `201 Created` with public metadata:

```json
{"document":{"id":14,"business_id":7,"original_filename":"receipt.pdf","file_type":"pdf","file_size":18452,"processing_status":"uploaded","created_at":"2026-12-06T10:30:00Z"}}
```

The upload body limit is 10 MiB plus 64 KiB. The file itself is limited to 10 MiB, and multipart headers, boundaries, and other framing are limited to 64 KiB even for smaller files. Other routes keep the configured `MAX_REQUEST_BODY_BYTES` limit (1 MiB by default).

Uploads stream into temporary files and are published under generated filenames in private `backend/uploads/` business directories. PostgreSQL stores the metadata and the relative storage reference. File extensions and signatures are checked before storage. These preliminary format checks cannot detect malware or prove a document is safe to open.

Errors include `400` for empty files or unsafe filenames, `401` for invalid or missing authentication, `404` for absent or non-owned businesses, `413` for excessive size, `415` for an unsupported format or signature mismatch, `422` for a missing or malformed upload field, and generic `500` for storage or database failures.

### Document management

Every route requires `Authorization: Bearer <access_token>`. You must own the business, and the document ID must belong to that business. Metadata responses exclude the storage filename, internal path, and extracted text.

Register and sign in, create a business, then upload a document to that business. Use the list or upload response to get the document ID. You can retrieve its metadata, download the original bytes, and delete it when it is no longer needed. After deletion commits, the metadata and download endpoints return `404`.

| Method and path | Success |
|---|---|
| `GET /businesses/{business_id}/documents` | `200` with a paginated list of document metadata |
| `GET /businesses/{business_id}/documents/{document_id}` | `200` with `{"document": {…}}`, the same metadata shape as upload |
| `GET /businesses/{business_id}/documents/{document_id}/download` | `200` with the original file streamed as an attachment |
| `DELETE /businesses/{business_id}/documents/{document_id}` | `204` with an empty response body |

List filters accept `processing_status` (`uploaded`, `processing`, `completed`, `failed`) and `file_type` (`pdf`, `jpg`, `jpeg`, `png`). Filters match exact values and apply before counting and paginating. The `page` default is `1`, and `page_size` defaults to `20` with a range of `1`–`100`. Documents are ordered by creation time, newest first, then highest document ID first. An empty or out of range page returns `items: []`.

```http
GET /businesses/7/documents?processing_status=uploaded&file_type=pdf&page=1&page_size=10
Authorization: Bearer <access_token>
```

```json
{"items":[{"id":14,"business_id":7,"original_filename":"receipt.pdf","file_type":"pdf","file_size":18452,"processing_status":"uploaded","created_at":"2026-12-06T10:30:00Z"}],"page":1,"page_size":10,"total_items":1,"total_pages":1,"has_next":false,"has_previous":false}
```

```powershell
curl.exe -H "Authorization: Bearer $token" -o receipt.pdf http://127.0.0.1:8000/businesses/7/documents/14/download
curl.exe -X DELETE -H "Authorization: Bearer $token" http://127.0.0.1:8000/businesses/7/documents/14
```

Downloads use the stored format's media type, an encoded attachment filename, and `Cache-Control: private, no-store`. The API checks the file's size against its metadata before streaming. Allowed frontend origins can read `Content-Disposition`. Downloads return `404` if the file is missing. Other errors include `401` for missing or invalid authentication, `404` for an unavailable business or document, `409` when deletion conflicts with processing, another deletion, or an active file handle, `422` for invalid route or filter parameters, and generic `500` responses for storage or database failures before deletion commits.

Deletion locks the document row in PostgreSQL, stages the file in private storage, deletes and commits the metadata, then removes the staged file. If the file was already absent, the metadata can still be deleted. If the database write fails, the API attempts to restore the staged file and roll back. After a successful commit the API returns `204`, even if final removal of the private staged file fails. The failure emits an error log for operator review. On Windows, if an active download prevents the file from moving, the API returns `409` and leaves the row and file available for a later retry. A process crash, failed restoration, or ambiguous database commit can require reconciliation. Keep the upload directory writable only by the application account and trusted operators.

#### Read-only storage reconciliation

Call `reconcile_document_storage(db)` from `backend.app.services.document_reconciliation` in an operator context with a SQLAlchemy session. The report identifies missing files, files without matching rows, temporary files older than one hour by default, staged deletions, and unsafe paths. It reads metadata and directory entries without opening document contents, changing rows, following links, or deleting files. Treat findings as candidates for review. Pause uploads and deletions before running to get a stable view, and keep the report private.

#### PostgreSQL document integration tests

Provision the dedicated `khatabridge_test` database and set `TEST_DATABASE_URL` in the shell to its `postgresql+psycopg` URL. Its test role needs permission to create a schema in that database. Run from the project root:

```powershell
python -m pytest -q tests/test_document_postgresql.py
```

The tests verify the server-reported database name on each connection and use Alembic to upgrade a new isolated schema. Only that temporary schema is removed during teardown. An unavailable configured database fails setup. With `TEST_DATABASE_URL` unset, the database-dependent PostgreSQL cases are skipped and the ordinary suite uses temporary SQLite fixtures.

Documents can be managed through the API. The project has no public document sharing or automatic extraction. A future business deletion flow will need to clean up physical files because database cascades only remove document rows.

### Transactions

Create a transaction for an owned business:

```http
POST /businesses/7/transactions
Authorization: Bearer <access_token>
Content-Type: application/json
```

```json
{"transaction_date":"2026-12-01","description":"Daily sale","amount":"125.5000","transaction_type":"income","category":"Sales"}
```

The date must be valid; description cannot be blank; amount must be positive and finite with at most four fractional digits; type must be `income` or `expense`. Category is optional and nullable; a provided blank string is rejected. Amount accepts a JSON number or decimal string.

Success `201` wraps `transaction`, containing `id`, `business_id`, `transaction_date`, `description`, `amount`, `transaction_type`, `category`, and `created_at`. Errors: `401`, `404`, `413`, `422`, and generic database `500`.

List transactions with `GET /businesses/{business_id}/transactions`. Optional query parameters:

- `category`: exact match after trimming the query value.
- `page`: one-based, default `1`, minimum `1`.
- `page_size`: default `20`, range `1`–`100`.

Results are ordered by transaction date descending, then ID descending. Category filtering occurs before counting and pagination. Example:

```http
GET /businesses/7/transactions?category=Sales&page=2&page_size=10
Authorization: Bearer <access_token>
```

Response shape:

```json
{"items":[],"page":2,"page_size":10,"total_items":0,"total_pages":0,"has_next":false,"has_previous":true}
```

Other response fields per item are the transaction fields listed above. Errors: `401`, `404`, `422`.

### Financial summaries

Summary routes require an owned business. `start_date` and `end_date` are optional `YYYY-MM-DD` values, inclusive, and either can be supplied alone. A start after end returns `422`.

- `GET /businesses/{business_id}/summary` returns `total_income`, `total_expenses`, `net_cash_flow`, and `transaction_count`. Empty periods return zero totals and count.
- `GET /businesses/{business_id}/category-summary` returns `category_summaries`, each with `category`, income, expenses, net cash flow, and count. Null category is labeled `Uncategorized`.
- `GET /businesses/{business_id}/monthly-summary` returns `monthly_summaries`, grouped by calendar month in chronological order, with month, totals, net flow, and count. It accepts the same date filters.

Example empty business summary: `{"total_income":"0.0000","total_expenses":"0.0000","net_cash_flow":"0.0000","transaction_count":0}`. Monetary totals are strings with exactly four fractional digits. Summary errors: `401`, `404`, `500`; date errors also return `422` on date-filtered endpoints.

### Monetary precision

Transaction amounts are stored in PostgreSQL `NUMERIC(18,4)` and calculations use Python `Decimal`. API transaction and summary monetary values are strings such as `"0.3000"`. `Business.monthly_revenue` remains a Float field and has different precision characteristics; see [Database design](#database-design).

## Database design

Application records are stored in PostgreSQL database `khatabridge`. SQLAlchemy models have these relationships:

```mermaid
erDiagram
    USER ||--o{ BUSINESS : owns
    BUSINESS ||--o{ TRANSACTION : records

    USER {
        integer id PK
        string login_identifier UK
        string password_hash
    }
    BUSINESS {
        integer id PK
        integer owner_id FK "nullable for legacy rows"
        string business_name
        string owner_name
        string business_type
        float monthly_revenue
    }
    TRANSACTION {
        integer id PK
        integer business_id FK
        date transaction_date
        string description
        numeric_18_4 amount
        string transaction_type
        string category "nullable"
        datetime created_at
    }
```

`Business.owner_id` is nullable so existing businesses can remain unassigned until explicitly associated with their rightful user. Transactions reference their business. Transaction money uses `NUMERIC(18,4)` (14 integer digits and 4 decimal places). `monthly_revenue` is profile information, is stored as Float, and is not used by transaction summaries. Float storage can introduce binary rounding. A future separate migration should choose a suitable NUMERIC precision and scale and define how existing values are rounded; changing stored values may be necessary at that boundary.

## Security

- **Password storage:** Argon2 hashes passwords; plaintext and hashes are not returned by account endpoints.
- **Bearer authentication:** JWT access tokens use HS256 and a configured expiry. Logout and token revocation are not implemented.
- **Ownership:** every business-specific route checks the authenticated user's ID together with the requested business ID.
- **Rate limiting:** Redis shares login limits by identifier and IP and registration limits by IP across workers. Rejected requests return `429` and `Retry-After`.
- **Request size:** body limit defaults to 1 MiB and is configurable.
- **CORS:** disabled by default; exact origins are configurable. Wildcard origin with credentials is rejected.
- **Security headers:** `X-Content-Type-Options`, `Referrer-Policy`, and `X-Frame-Options` are set. HSTS is not enabled in the app; configure it at the HTTPS edge after TLS is deployed.
- **Database safety:** application URLs must target PostgreSQL `khatabridge`. Alembic manages schema changes. PostgreSQL test fixtures verify identity before destructive cleanup.
- **Health checks:** readiness tests PostgreSQL and Redis without returning connection details; liveness avoids dependency checks.

This repository does not claim that production hosting, TLS termination, or deployment operations are complete.

## Testing

Run the test suite from the project root:

```powershell
python -m pytest -q
```

Tests cover request validation, authentication and ownership, rate limiting, HTTP security, response schemas, health checks, database safeguards, Decimal calculations, and migrations.

By default, fixtures create temporary SQLite databases and override the app database dependency; they do not connect to the PostgreSQL application database. PostgreSQL testing is supported through a dedicated `TEST_DATABASE_URL`. The fixture checks connected database identities and refuses table cleanup when the test database is the application database or identity cannot be verified.

## Implementation status and roadmap

### Implemented

- FastAPI backend and PostgreSQL persistence managed by Alembic.
- User authentication and business ownership enforcement.
- Business profiles, manual transactions, category filtering, and pagination.
- Business, category, and monthly financial summaries.
- Shared Redis rate limiting and HTTP security controls.

### Planned

1. Complete React frontend integration.
2. Decide whether to migrate `monthly_revenue` to a fixed-precision NUMERIC column in a separate phase.
3. Scope additional onboarding features independently; OCR and AI workflows are not currently available.

No delivery dates are promised.

## Contributing

1. Fork the repository and create a focused branch.
2. Configure local PostgreSQL and Redis and install dependencies using [Getting started](#getting-started).
3. Make a focused change and add or update tests.
4. Run `python -m pytest -q` and `git diff --check`.
5. Open a pull request describing the change and the checks performed.

Do not commit credentials, local database files, dumps, or generated caches.

## License

No license file or license declaration was found in the repository during this update. Licensing has not yet been specified.
