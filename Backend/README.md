# Coffee Shop Management System API

FastAPI backend for the Coffee Shop Management System. It serves the management and POS APIs, stores local operational data in SQLite, and queues changes for a separately configured PostgreSQL cloud database.

## Features

- JWT authentication and role-based API dependencies.
- Product/category, customer, table, order, payment, inventory, expense, report, staff, discount, workspace, and poster routes.
- Local SQLite storage and an offline-to-online synchronization outbox.
- Alembic migrations for the configured cloud database.
- OpenAPI documentation through FastAPI Swagger UI and ReDoc.

## Architecture and limitations

- `API_DATABASE_MODE=local` routes API requests to the local SQLite session (`LOCAL_DATABASE_URL`) and enables the SQLite-to-PostgreSQL offline sync worker. This is the default laptop mode.
- `API_DATABASE_MODE=postgres` routes API requests directly to the shared PostgreSQL database configured by `DATABASE_URL`; the local-to-cloud sync worker is disabled in this mode.
- Sync tests use isolated SQLite databases to simulate the cloud. A live Neon connection and production synchronization have not been verified.
- The sync worker and local SQLite primary-store design are for the single-laptop offline workflow. Hosted deployments should use `API_DATABASE_MODE=postgres` and apply Alembic migrations before starting the API. PostgreSQL-primary mode has not yet been verified against a disposable PostgreSQL server or live Neon.
- AI text/image generation and external image services require internet access and their provider credentials.
- Poster generation and deletion require manager/admin access; poster history, poster downloads, and uploaded files require authentication. The current Frontend uses direct image/download URLs, so it must send bearer-authenticated requests (for example, fetch image blobs) before these protected assets can display or download.

## Requirements

- Python 3.10 or later.
- PostgreSQL/Neon connection string for cloud synchronization and migrations.
- Internet access is optional for local operations, but required to reach Neon and external AI services.

## Install

PowerShell:

```powershell
Set-Location .\Backend
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` with private values before starting the API. `DATABASE_URL` and `SECRET_KEY` are required by the current settings. Keep `.env`, database files, and provider credentials out of Git; never copy secrets into frontend configuration.

### Environment variables

| Variable | Required | Purpose |
|---|---:|---|
| `DATABASE_URL` | Yes | Cloud PostgreSQL URL used by cloud sync and Alembic. |
| `API_DATABASE_MODE` | No | `local` (default) uses SQLite and sync; `postgres` uses `DATABASE_URL` as the API primary and disables local-to-cloud replication. |
| `LOCAL_DATABASE_URL` | No | Local SQLite URL; defaults to the persistent `Backend/coffee_shop.db` path. |
| `SECRET_KEY` | Yes | Private signing key for JWTs. Generate a strong random value. |
| `ALGORITHM` | No | JWT signing algorithm; defaults to `HS256`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | JWT expiration in minutes; defaults to `30`. |
| `PUBLIC_REGISTRATION_ENABLED` | No | Defaults to `false`; set to `true` only when anonymous cashier sign-up is intended. |
| `CORS_ORIGINS` | No | Comma-separated exact HTTP(S) frontend origins; do not use `*`. Local development origins remain enabled. |
| `GEMINI_API_KEY` | No | External AI generation key. |
| `SYNC_INTERVAL_SECONDS` | No | Background sync interval; defaults to `15`. |
| `CLOUD_HEALTH_TIMEOUT_SECONDS` | No | Cloud database connection timeout; defaults to `3`. |

See [.env.example](./.env.example) for placeholders only. Do not use the example secret or database URL.

## Run locally

From `Backend`:

```powershell
.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Local SQLite schema initialization runs during application import/startup. Keep `coffee_shop.db` to preserve local data. The API root health endpoint is `GET /`; `GET /db-check` checks the local database and reports sync status.

## API reference

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

The routers are registered under these prefixes; Swagger is the authoritative per-operation reference for methods, schemas, authentication, and error responses.

| Prefix | Purpose |
|---|---|
| `/auth` | Login, registration, current user, and authentication operations. |
| `/categories`, `/menus` | Product catalog and category management. |
| `/customers`, `/tables`, `/workspace` | Customer, table, booking, and workspace operations. |
| `/orders`, `/payments`, `/receipts` | Order lifecycle, checkout, and receipt operations. |
| `/inventory`, `/discounts`, `/expenses` | Stock, discount, and expense management. |
| `/dashboard`, `/reports` | Dashboard summaries and reports. |
| `/users`, `/settings` | Staff and system settings. |
| `/sync` | Connection status, sync runs, records, and conflicts. |
| `/ai`, `/ai-poster` | External AI generation and poster operations. |

Menu numeric IDs are local to the configured primary database. Use `GET /menus/{id}` for that database's numeric ID, or `GET /menus/by-uuid/{uuid}` to address a menu consistently across local and cloud databases.

Protected endpoints require `Authorization: Bearer <access_token>`. Obtain a token through `/auth/login`. Role requirements are defined by the route dependencies. Do not treat frontend-hidden controls as authorization.

## Database migrations

Alembic uses `DATABASE_URL`, not `LOCAL_DATABASE_URL`. Review the target URL before applying migrations; `upgrade head` changes that database.

```powershell
Set-Location .\Backend
.\venv\Scripts\alembic.exe -c alembic.ini heads
.\venv\Scripts\alembic.exe -c alembic.ini history
.\venv\Scripts\alembic.exe -c alembic.ini upgrade head
```

The current migration graph has one head (`e6f4a2c91b73`). Run migrations only after backing up the intended database. Local SQLite schema creation is handled separately by `ensure_local_schema`; it does not mean the Alembic cloud migrations have been applied.

## Offline and online synchronization

In local mode, operations write to SQLite and enqueue synchronization records. The background worker checks cloud connectivity and retries pending records when the configured cloud database is reachable. Application-originated deletes publish durable cloud tombstones. Other devices soft-deactivate the corresponding local row without physically deleting it; if local edits are pending, synchronization records a conflict instead. Direct SQL deletes made outside the application do not create tombstones. Conflict handling preserves competing values for review; do not delete unsynchronized local data.

In PostgreSQL-primary mode, API operations use PostgreSQL directly and the SQLite replication worker is not started. The `/sync` endpoints report zero pending replication work; they do not copy local SQLite records into PostgreSQL. Do not run both modes against the same database as concurrent writers or treat that as bidirectional synchronization.

The automated sync tests simulate the cloud with temporary SQLite databases. They verify offline writes, persistence after reopening the local database, sync deduplication, tombstone propagation, preservation of historical references, and conflict resolution. They do **not** prove connectivity or correctness against a live Neon database.

For a laptop demo, start this backend locally and the frontend's local preview, load the data/pages needed while online, then disconnect internet while keeping both local processes running. AI generation and external services will not work offline.

## Tests

From `Backend`:

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

Focused offline/security tests:

```powershell
.\venv\Scripts\python.exe -m pytest .\tests\test_offline_sync.py .\tests\test_update_admin_password.py -q
```

The password reset helper prompts for and confirms a password without echoing it, updates the local password hash, increments the token version, and queues the change for cloud synchronization:

```powershell
.\venv\Scripts\python.exe .\update_admin_password.py
```

## CORS and frontend integration

Set `CORS_ORIGINS` to the actual frontend origin, for example `https://shop.example.com` (scheme and host, no path). Multiple exact origins can be comma-separated. Do not use wildcard origins with credentials. The configured local development origins remain enabled.

Frontend API base URL should point to the deployed API only after deployment is approved and verified. Keep `DATABASE_URL` and `SECRET_KEY` on the backend; never put them in a `VITE_*` variable.

## Deployment status

No Render service configuration is included. For a hosted service, set `API_DATABASE_MODE=postgres`, apply the reviewed Alembic migration chain to a disposable PostgreSQL database first, and configure production secrets plus the exact frontend CORS origin. Create/secure an initial administrator before leaving public registration disabled. Preserve local `API_DATABASE_MODE=local` for the laptop offline workflow. PostgreSQL-primary mode has not yet been tested against PostgreSQL; do not deploy until that validation and migration-history review are complete. No deployment or live database test has been performed.
