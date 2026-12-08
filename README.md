# KhataBridge

**Financial onboarding for informal micro-businesses, built around records owners already have.**

KhataBridge helps small business owners organize business profiles, manually recorded income and expenses, and supporting documents. Many informal businesses rely on notebooks, receipts, messages, or memory; their records can be hard to summarize for a financial provider. KhataBridge is being built as a **financial translator and onboarding aid**, not an autonomous credit approval or rejection system.

> **Today:** FastAPI backend and React + TypeScript frontend support accounts, owned business profiles, manual transactions, basic analytics, and private document management. Native PDF text extraction exists internally. OCR experiments are complete, but production OCR and automated document processing have not started.

## Contents

- [Example and status](#example-and-status)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [Workflows](#workflows)
- [Implemented modules](#implemented-modules)
  - [Authentication and ownership](#authentication-and-ownership)
  - [Business profiles](#business-profiles)
  - [Transactions and analytics](#transactions-and-analytics)
  - [Document management](#document-management)
  - [Extraction and native PDFs](#extraction-and-native-pdfs)
  - [OCR experiments](#ocr-experiments)
- [Database design](#database-design)
- [Security](#security)
- [API reference](#api-reference)
- [Repository structure](#repository-structure)
- [Windows setup](#windows-setup)
- [Configuration](#configuration)
- [Testing](#testing)
- [Roadmap and limitations](#roadmap-and-limitations)
- [Contributing](#contributing)
- [License](#license)

## Example and status

A shop owner keeps sales in a notebook and supplier receipts in a folder. **Today**, the owner can create a profile, enter income and expenses, inspect summaries, and privately upload source documents. **Later**, document processing may extract candidate values and ask the owner to verify them before saving records. This would support readiness discussions without making lending decisions.

| Module | Status | Evidence/scope |
|---|---|---|
| PostgreSQL, SQLAlchemy, Alembic, FastAPI | Implemented | API, models and versioned migrations. |
| Argon2 registration, JWT login, ownership, Redis limits | Implemented | Protected backend routes and in-memory frontend session. |
| React + TypeScript | Implemented | Login, registration, business, transactions and analytics workspaces. |
| Financial summaries | Implemented | Overall, category and monthly summaries; date filters where supported. |
| Private document APIs | Implemented | Upload, list, metadata, download and delete. No document UI. |
| Extraction interface and native pypdf engine | Implemented internally | Library service only; upload does not trigger it. |
| Pillow, pytesseract, Tesseract, English data | Environment verified | Windows setup verified for experiments. |
| Standalone OCR and preprocessing experiments | Experimentally verified | Synthetic receipt only; see [full report](docs/ocr-experiment-results.md). |
| Production OCR, scanned PDFs, processing orchestration | Planned | Not implemented; Stage 4.2.3.5 has not started. |
| Conversational AI, RAG and readiness reports | Planned | Not implemented. |
| Public deployment | Planned | Not configured. |

“Implemented internally” means code exists but is not an end-user feature.

## Technology stack

| Area | Technology | Role |
|---|---|---|
| Frontend | React, TypeScript, Vite, React Router | Web UI, types, development server, routing. Package ranges say latest; lockfile records installed versions. |
| API | FastAPI, Pydantic | Routes, validation, OpenAPI. |
| Persistence | SQLAlchemy, PostgreSQL, Alembic | ORM, application database khatabridge, schema migrations. |
| Auth/security | pwdlib Argon2, PyJWT, Redis | Password hashes, HS256 bearer tokens, shared rate limits. |
| Financial values | PostgreSQL NUMERIC(18,4), Python Decimal | Exact transaction storage/calculation. |
| Document extraction | pypdf 7.3.0 | Native embedded PDF text, page by page. |
| OCR experiment | Pillow 13.0.0, pytesseract 0.3.13, Tesseract 5.5.5 | Standalone local experiments, not production OCR. |
| Tests | pytest, HTTPX, Vitest, React Testing Library | Backend and frontend verification. |

## Architecture

~~~mermaid
flowchart LR
    Owner[Business owner] --> Web[React and TypeScript]
    Web -->|HTTP JSON and bearer token| API[FastAPI]
    API --> Auth[JWT and ownership checks]
    API --> Biz[Business profiles]
    API --> Tx[Transactions]
    API --> Analytics[Financial analytics]
    API --> Docs[Document APIs]
    Auth --> ORM[SQLAlchemy]
    Biz --> ORM
    Tx --> ORM
    Analytics --> ORM
    Docs --> ORM
    ORM --> DB[(PostgreSQL khatabridge)]
    Auth --> Redis[(Shared rate-limit storage)]
    Docs --> Files[Private document files]
    Docs -. not wired to upload .-> Extract[Extraction interface and registry]
    Extract --> PDF[Native PDF engine: pypdf]
    OCR[Planned production OCR] -. not implemented .-> Extract
~~~

React sends JSON and bearer-authenticated HTTP requests to FastAPI. FastAPI validates and authorizes, SQLAlchemy accesses PostgreSQL, Redis shares auth limits, and document bytes stay in private filesystem storage. Extraction is internal and not part of the upload request workflow.

## Workflows

~~~mermaid
flowchart LR
    Register[Register] --> Login[Login]
    Login --> Business[Select or create business]
    Business --> Transactions[Record transactions]
    Transactions --> Analytics[Review summaries]
    Business --> Documents[Upload/manage documents]
~~~

Future-only workflow:

~~~mermaid
flowchart LR
    Upload[Uploaded document] --> Extract[Text extraction]
    Extract --> Interpret[Candidate financial details]
    Interpret --> Verify[Owner review]
    Verify --> Records[Structured records]
    Records --> Assist[Readiness assistance]
~~~

## Implemented modules

### Authentication and ownership

Registration requires a login identifier and password 12–128 characters long, not all whitespace. Argon2 hashes passwords. Login returns a short-lived HS256 JWT with expiry. Protected calls send Authorization: Bearer. The backend validates claims and resolves the user; business routes match both business ID and owner ID. Foreign and nonexistent businesses both return 404.

Redis limits login by a keyed identifier and client IP and limits registration by IP. Responses use generic 429 errors and Retry-After. The browser keeps tokens in memory; refresh requires login again. Expiry and protected-request 401 clear the session. Logout is client-side only; no revocation or refresh route exists.

~~~mermaid
sequenceDiagram
    actor Owner
    participant UI as React
    participant API as FastAPI
    participant Redis
    participant DB as PostgreSQL
    Owner->>UI: Login credentials
    UI->>API: POST /auth/login
    API->>Redis: Check limits
    API->>DB: Verify Argon2 hash
    API-->>UI: access_token and expires_in
    UI->>API: Protected request with bearer token
    API->>DB: Verify identity and ownership
~~~

### Business profiles

The user can create, list, retrieve, and switch among owned profiles. Creation accepts business_name, owner_name, business_type and monthly_revenue; the server assigns ownership. Text fields are trimmed and must be nonempty; revenue must be nonnegative. Listing is ascending by ID. There are no business update/delete routes.

Business.monthly_revenue is still SQLAlchemy Float. It is formatted to four decimals in API responses but is not used in transaction calculations. Formatting cannot reverse Float precision loss. A future migration needs agreed precision/scale and a historical rounding policy.

### Transactions and analytics

Transactions have transaction_date, nonblank description, positive amount, transaction_type income/expense, optional free-text category (null allowed; supplied blank rejected). Amount accepts JSON number or decimal string, at most 14 integer and 4 fractional digits, stored as PostgreSQL NUMERIC(18,4), calculated using Decimal, returned as a four-decimal string. The frontend preserves money strings.

~~~json
{
  "transaction_date": "2026-12-09",
  "description": "Rice sale",
  "amount": "250.0000",
  "transaction_type": "income",
  "category": "Sales"
}
~~~

History sorts newest date first and ID descending for ties. Category filtering is exact after trimming; pagination is page 1, page_size 20 by default, each bounded 1–100. Summaries report income, expenses, net cash flow and count. Optional date bounds on overall/monthly summaries are inclusive YYYY-MM-DD. Category nulls appear as Uncategorized. Net cash flow is not accounting profit. Frontend chart sizing uses bounded integer conversion for display only, not totals.

### Document management

Upload accepts one PDF/JPG/JPEG/PNG file, up to 10 MiB, plus at most 64 KiB multipart overhead. The server checks filename, extension and binary signature; streams chunks to a temporary file and publishes a UUID path under backend/uploads/<business_id>/. PostgreSQL stores metadata, while the file remains private on disk. Downloads require authentication/ownership and stream as private attachments. Listing is paginated and can filter status or type. Deletion stages the file around the database transaction and restores on DB failure. Reconciliation helpers report and repair metadata/filesystem inconsistencies.

Signature checks are preliminary format validation, not malware detection. The upload API does not run extraction. Document management UI is not implemented.

~~~mermaid
flowchart TD
    Req[Authenticated multipart upload] --> Limit[Body and file limits]
    Limit --> Own{Owned business?}
    Own -->|No| Deny[404 before parsing]
    Own -->|Yes| Check[Filename, extension and signature]
    Check --> Temp[Stream to temporary file]
    Temp --> File[Publish generated UUID file]
    File --> Row[Commit PostgreSQL metadata]
    Row -. failure .-> Clean[Remove stored file]
~~~

### Extraction and native PDFs

The extraction package provides validated input, ExtractionEngine protocol, registry, configuration, standardized page results, warnings, duration and optional confidence. The registry chooses an available engine for a format.

~~~mermaid
flowchart LR
    Input[Validated input] --> Registry[Engine registry]
    Config[Limits/config] --> Registry
    Registry --> Engine[ExtractionEngine]
    Engine --> Native[NativePDFExtractor]
    Native --> Pypdf[pypdf]
    Engine -. future .-> OCR[Production OCR]
    Native --> Result[Page text, method, warnings, duration]
~~~

The document model permits uploaded, processing, completed and failed states, but there is no orchestration to advance states or persist extraction results. NativePDFExtractor reads embedded PDF text page by page; it does not read scanned pixels. It rejects malformed, encrypted, or wholly textless documents with safe errors. Page/character and parser-output limits exist, but cooperative time checks cannot stop a single parser call or enforce hard process memory limits. Separate worker isolation remains necessary.

| Native PDF | OCR |
|---|---|
| Reads embedded text objects. | Recognizes pixels. |
| Internal pypdf engine exists. | Only standalone experiment exists. |
| No rendering required. | Needs OCR binary, language data and resource controls. |
| Confidence is None. | Experimental scores are heuristic, not calibrated. |

### OCR experiments

The verified experiment environment was Windows 11, Python 3.12.5, Pillow 13.0.0, pytesseract 0.3.13, Tesseract 5.5.5, Leptonica 1.87.0, with eng and osd language data. It used no external OCR API.

A clean synthetic receipt's five lines and four amounts were recognized exactly. pytesseract 0.3.13 Output.DICT converts TSV fields with integer conversion and truncates fractional confidence. Parsing raw TSV from Output.STRING with csv and Decimal preserved precision. The 11-word clean-receipt mean was about 96.606395 on a 0–100 scale; this is an experimental heuristic, not a calibrated probability.

All 34 preprocessing benchmark runs and detailed methods are documented in [docs/ocr-experiment-results.md](docs/ocr-experiment-results.md). They covered seven synthetic degradations. Known-angle correction fixed the rotated sample; this was not automatic deskewing. Fixed threshold 160 caused zero words on the dimmed sample. Most other variants were already recognized exactly without preprocessing. 102 generated image/raw output artifacts reproduced with matching hashes. This does not establish real-world accuracy, handwriting support or production readiness.

## Database design

~~~mermaid
erDiagram
    USERS ||--o{ BUSINESSES : owns
    BUSINESSES ||--o{ TRANSACTIONS : records
    BUSINESSES ||--o{ DOCUMENTS : supports
    USERS {
        int id PK
        string login_identifier UK
        string password_hash
    }
    BUSINESSES {
        int id PK
        string business_name
        string owner_name
        string business_type
        float monthly_revenue
        int owner_id FK nullable
    }
    TRANSACTIONS {
        int id PK
        int business_id FK
        date transaction_date
        string description
        numeric_18_4 amount
        string transaction_type
        string category nullable
        datetime created_at
    }
    DOCUMENTS {
        int id PK
        int business_id FK
        string original_filename
        string stored_filename UK
        string file_path
        string file_type
        int file_size
        string processing_status
        text extracted_text nullable
        datetime created_at
    }
~~~

| Table | Key facts |
|---|---|
| users | Unique login_identifier; password_hash contains Argon2 output. |
| businesses | Profile data; nullable owner_id preserves existing unassigned businesses. |
| transactions | Business foreign key; NUMERIC(18,4) amount; income/expense constraint; nullable category. |
| documents | Business foreign key with cascade delete; unique stored filename; type/status/positive-size constraints; optional extracted_text. |

Users own many businesses; businesses have many transactions and documents. Alembic revisions create the schema, ownership, transaction precision and document metadata. The precision migration rounds historical PostgreSQL transaction floats to four decimal places; downgrade cannot recover discarded precision. DATABASE_URL must target PostgreSQL khatabridge. Tests use temporary SQLite or isolated TEST_DATABASE_URL. PostgreSQL fixtures verify server identity and refuse unsafe destructive setup.

## Security

Implemented protections: Argon2 password hashing; strong environment-validated JWT secret and HS256; per-business ownership checks; shared Redis rate limits; bounded streamed HTTP request bodies; exact-origin CORS; nosniff, referrer and frame headers; UUID private file storage and containment checks; authorization-checked downloads; environment-only secrets; isolated test-database safeguards; dependency readiness probes; extraction input limits and safe errors.

CORS defaults to no origins and credentials false. The example enables only http://localhost:5173. Global body cap defaults to 1 MiB; document multipart request cap is file limit plus bounded overhead. These controls do not make the service fully secure or production-ready. TLS, operational secrets, monitoring, backup/recovery, and process-isolated document workers need production review.

## API reference

There are **19 HTTP operations across 16 paths**. Welcome, health, register, and login routes are public. Business and document operations use a bearer token and ownership checks. Error bodies generally use {"detail": ...}.

### General and health

| Method/path | Auth | Success | Errors | Response |
|---|---|---:|---|---|
| GET / | Public | 200 | — | {"message":"Welcome to KhataBridge"} |
| GET /health | Public | 200 | — | {"status":"healthy"} |
| GET /health/live | Public | 200 | — | {"status":"alive"} |
| GET /health/ready | Public | 200, 503 | dependency unavailable | status and PostgreSQL/Redis availability |

### Authentication

| Method/path | Auth | Success | Errors | Contract |
|---|---|---:|---|---|
| POST /auth/register | Public | 201 | 409, 413, 422, 429, 500 | login_identifier/password in; id/login_identifier out. |
| POST /auth/login | Public | 200 | 401, 413, 422, 429 | login_identifier/password in; access_token, token_type, expires_in seconds out. |

~~~json
{
  "login_identifier": "owner@example.test",
  "password": "a-long-example-password"
}
~~~

### Business profiles

| Method/path | Auth | Success | Errors | Purpose |
|---|---|---:|---|---|
| POST /businesses | Bearer | 201 | 401, 413, 422, 500 | Create profile; server assigns owner. |
| GET /businesses | Bearer | 200 | 401 | List own profiles, ID ascending. |
| GET /businesses/{business_id} | Bearer | 200 | 401, 404 | Read owned profile. |

Create body: business_name, owner_name, business_type, monthly_revenue. Response shape is message plus business; profile fields are id, those four properties, revenue string with four decimals. owner_id is not exposed.

~~~json
{
  "business_name": "Example Store",
  "owner_name": "Asha",
  "business_type": "Retail",
  "monthly_revenue": 25000
}
~~~

### Transactions

| Method/path | Auth | Success | Errors | Purpose |
|---|---|---:|---|---|
| POST /businesses/{business_id}/transactions | Bearer | 201 | 401, 404, 413, 422, 500 | Create transaction. |
| GET /businesses/{business_id}/transactions | Bearer | 200 | 401, 404, 422 | List page and optional category. |

Query: page default 1; page_size default 20, maximum 100; category is trimmed then matched exactly. Sort: transaction date descending, ID descending. Out-of-range pages have empty items and real totals.

~~~http
GET /businesses/12/transactions?page=2&page_size=20&category=Supplies
Authorization: Bearer <access-token>
~~~

~~~json
{
  "items": [{"id": 41, "business_id": 12, "transaction_date": "2026-12-09", "description": "Flour purchase", "amount": "80.0000", "transaction_type": "expense", "category": "Supplies", "created_at": "2026-12-09T12:00:00"}],
  "page": 2,
  "page_size": 20,
  "total_items": 35,
  "total_pages": 2,
  "has_next": false,
  "has_previous": true
}
~~~

Create date is YYYY-MM-DD; description cannot be blank; amount must be finite and positive with maximum 14 integer and 4 fractional digits; type is income or expense; category may be null, but supplied whitespace-only string is invalid.

### Financial analytics

| Method/path | Auth | Success | Errors | Response |
|---|---|---:|---|---|
| GET /businesses/{business_id}/summary | Bearer | 200 | 401, 404, 422, 500 | total_income, total_expenses, net_cash_flow strings and transaction_count. |
| GET /businesses/{business_id}/category-summary | Bearer | 200 | 401, 404, 500 | category_summaries with Uncategorized for null. |
| GET /businesses/{business_id}/monthly-summary | Bearer | 200 | 401, 404, 422, 500 | monthly_summaries in chronological order. |

Optional start_date and end_date are inclusive YYYY-MM-DD bounds, used independently or together. Reversed ranges return 422. Money is four-decimal strings.

### Documents

| Method/path | Auth | Success | Errors | Purpose |
|---|---|---:|---|---|
| POST /businesses/{business_id}/documents | Bearer | 201 | 400, 401, 404, 413, 415, 422, 500 | Multipart upload, one file field. |
| GET /businesses/{business_id}/documents | Bearer | 200 | 401, 404, 422, 500 | Paginated list; status/type filters. |
| GET /businesses/{business_id}/documents/{document_id} | Bearer | 200 | 401, 404, 422, 500 | Read metadata. |
| GET /businesses/{business_id}/documents/{document_id}/download | Bearer | 200 | 401, 404, 422, 500 | Private attachment download. |
| DELETE /businesses/{business_id}/documents/{document_id} | Bearer | 204 | 401, 404, 409, 422, 500 | Controlled delete. |

Document pagination defaults to page 1 and page_size 20, maximum 100; newest first by created_at and ID. Allowed status: uploaded, processing, completed, failed. Types: pdf, jpg, jpeg, png. Upload response exposes id, business_id, original_filename, file_type, file_size, processing_status and created_at, not internal path or extracted text.

FastAPI generates OpenAPI from routes and schemas. Start the backend and use Swagger UI at http://127.0.0.1:8000/docs; authorize with a bearer token for protected routes. ReDoc is at /redoc.

## Repository structure

~~~text
KhataBridge/
├── backend/app/
│   ├── main.py                 # API, auth, ownership and business routes
│   ├── models.py               # SQLAlchemy models
│   ├── schemas.py              # Response schemas
│   ├── database.py             # Database URL validation and test safety
│   ├── http_security.py        # Request limits, CORS, security headers
│   ├── routers/documents.py   # Document endpoints
│   └── services/               # Storage, validation, reconciliation, extraction
├── frontend/src/
│   ├── api/                    # Typed API clients
│   ├── auth/                   # In-memory session and route guard
│   ├── pages/                  # Login, business, transaction, analytics views
│   └── test/                   # Frontend test setup
├── migrations/                 # Alembic environment and revisions
├── tests/                      # Backend tests and fixtures
├── docs/ocr-experiment-results.md
├── .env.example
├── requirements*.txt
└── README.md
~~~

## Windows setup

Run commands from the repository root unless stated otherwise. Backend runtime needs PostgreSQL and Redis; frontend needs Node.js/npm. OCR system packages are optional.

### Prerequisites and install

Install Python 3.12-compatible, PostgreSQL, Redis, Node.js/npm, and Git. Create a PostgreSQL database named khatabridge. Clone and install:

~~~powershell
git clone <repository-url>
Set-Location KhataBridge
python -m pip install -r requirements-dev.txt
~~~

A virtual environment is optional, not required by this developer setup.

### Configure and migrate

.env.example has placeholders and is **not loaded automatically**. Set process environment values in the backend PowerShell session:

~~~powershell
$env:DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/khatabridge"
$env:JWT_SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(32))")
$env:RATE_LIMIT_STORAGE_URL = "redis://localhost:6379/1"
$env:CORS_ALLOWED_ORIGINS = "http://localhost:5173"
$env:CORS_ALLOW_CREDENTIALS = "false"
python -m alembic upgrade head
~~~

Replace URL placeholders with local database credentials; never commit secrets. Alembic manages schema; startup does not call create_all(). Inspect and back up existing databases before migrations.

### Run backend and frontend

Backend, from repository root:

~~~powershell
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
~~~

API URL is http://127.0.0.1:8000. In a second PowerShell window:

~~~powershell
Set-Location frontend
npm install
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
npm run dev
~~~

Frontend origin is http://localhost:5173 and must match configured CORS. Swagger UI is http://127.0.0.1:8000/docs.

### Optional local OCR experiment

Requirements pin Pillow 13.0.0 and pytesseract 0.3.13. The verified MSYS2 UCRT64 setup used Tesseract 5.5.5-1 and English data 4.1.0-3. Update MSYS2 first using its official update guide, then use the UCRT64 shell:

~~~sh
pacman -Suy
# If terminal closes during update, reopen UCRT64 and repeat.
pacman -S --needed mingw-w64-ucrt-x86_64-tesseract-ocr mingw-w64-ucrt-x86_64-tesseract-data-eng
tesseract --version
~~~

In PowerShell, process-only setup (change MsysRoot if needed):

~~~powershell
$MsysRoot = "C:\\msys64"
$env:Path = "$MsysRoot\\ucrt64\\bin;$env:Path"
$env:TESSDATA_PREFIX = "$MsysRoot\\ucrt64\\share\\tessdata"
Get-Command tesseract.exe
tesseract --version
tesseract --list-langs
python -c "import PIL, pytesseract; print(PIL.__version__); print(pytesseract.__version__); print(pytesseract.get_tesseract_version()); print(pytesseract.get_languages())"
python -m pip check
~~~

Confirm eng is available. These settings do not permanently change PATH. Review distribution and library licenses before redistribution.

## Configuration

.env.example contains placeholders only and is not auto-loaded.

| Variable | Required | Default/example | Purpose |
|---|---:|---|---|
| DATABASE_URL | Yes | postgresql+psycopg://USER:PASSWORD@HOST:5432/khatabridge | Required PostgreSQL application database. |
| JWT_SECRET_KEY | Yes | Random secret at least 32 bytes | HS256 signing; weak/placeholders rejected. |
| ACCESS_TOKEN_EXPIRE_MINUTES | No | 30 | Positive token lifetime. |
| RATE_LIMIT_STORAGE_URL | Yes | redis://localhost:6379/1 or rediss://... | Shared Redis storage. |
| LOGIN_LIMIT_PER_IDENTIFIER | No | 5 | Identifier attempts per window. |
| LOGIN_LIMIT_PER_IP | No | 30 | IP attempts per window. |
| LOGIN_LIMIT_WINDOW_SECONDS | No | 900 | Login window. |
| REGISTRATION_LIMIT_PER_IP | No | 5 | Registration attempts per window. |
| REGISTRATION_LIMIT_WINDOW_SECONDS | No | 3600 | Registration window. |
| MAX_REQUEST_BODY_BYTES | No | 1048576 | Global limit, 1 MiB. |
| CORS_ALLOWED_ORIGINS | No | http://localhost:5173 | Comma-separated exact origins; empty disables CORS. |
| CORS_ALLOW_CREDENTIALS | No | false | Credentials setting; wildcard plus true is rejected. |
| TEST_DATABASE_URL | No | .../khatabridge_test | Dedicated PostgreSQL test DB; otherwise temp SQLite. |

Defaults: login 5 per identifier and 30 per IP per 15 minutes; registration 5 per IP per hour. Redis is mandatory, with no memory fallback. PostgreSQL test fixtures verify server identity and refuse unsafe destructive setup.

## Testing

From root:

~~~powershell
python -m pytest -q
python -m compileall -q backend tests
python -m pip check
git diff --check
~~~

From frontend/:

~~~powershell
npx vitest run --reporter=verbose --pool=forks --maxWorkers=1
npx tsc --noEmit
npm run build
~~~

Tests use temporary SQLite unless TEST_DATABASE_URL configures a dedicated PostgreSQL database. The fixture checks actual server identity, requires a test-designated database, and refuses destructive setup if identity is uncertain or matches the app DB. Dedicated PostgreSQL document tests are separate from the default suite.

At the checkpoint associated with 240d677, the previously reported backend result was **374 passed, 8 skipped**. This is historical, not newly run for this README update; skipped tests are not counted as passes. No frontend count is asserted here.

## Roadmap and limitations

~~~mermaid
flowchart LR
    Core[Implemented: auth, profiles, transactions, analytics] --> Docs[Implemented: private document APIs]
    Docs --> PDF[Implemented internally: native PDF]
    PDF --> Study[Experiments: standalone OCR]
    Study --> OCR[Planned: production OCR and scanned PDFs]
    OCR --> Jobs[Planned: processing orchestration]
    Jobs --> Review[Planned: owner-reviewed extraction]
    Review --> AI[Future: analytics, conversational agent, RAG]
    AI --> Reports[Future: readiness reports, multilingual support]
    Reports --> Deploy[Future: handwriting research and deployment]
~~~

Future work includes OCR resource/security enforcement, scanned PDFs, financial information extraction, advanced analytics, a conversational discovery agent, RAG-based scheme assistance, credit-readiness reports, multilingual support, handwriting recognition, and deployment. These are not delivered features; no dates or percentages are promised.

Current limits: production OCR and scanned PDF support are pending; real-world OCR accuracy, handwriting and automatic deskew are unverified/unimplemented; uploads do not trigger extraction; extraction orchestration, persistence and hard worker isolation are pending; document UI is absent; JWT revocation/refresh are absent; monthly_revenue remains Float; AI features and deployment remain planned.

## Contributing

Keep changes focused and follow the FastAPI, SQLAlchemy, Pydantic, React, and TypeScript patterns. Preserve PostgreSQL application configuration and isolated test safeguards. Add focused tests and run relevant checks. Never commit secrets, local databases, uploaded files, dependency folders, or generated output. Financial changes must preserve Decimal and NUMERIC(18,4) calculations and decimal-string responses.

## License

No LICENSE file or project license declaration is present at this checkpoint. Reuse and redistribution terms are not explicitly granted.
