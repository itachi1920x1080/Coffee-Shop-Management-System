# Backend Release Security Review

**Review date:** 2026-12-31

**Scope:** Static Backend release audit; no frontend edits, deployment, or production database access.

## Findings

| # | Severity | File | Lines | Finding | Confidence |
|---|----------|------|-------|---------|------------|
| 1 | HIGH | `app/api/routes/auth.py` | 29, 44 | Public self-registration creates cashier accounts without an approval or verification gate. The cashier role can reach business operations described in finding 2. | 9/10 |
| 2 | HIGH | `app/api/routes/expense.py`; `app/api/routes/inventory.py` | 14–36; 94–98 | Expense create/read/update/delete and manual inventory stock adjustment require only authentication, not manager/admin authorization. | 9/10 |
| 3 | HIGH | `uploads/images/menu_1.jpg`; `uploads/images/menu_1.png` | N/A | Both files are tracked repository assets. One contains a recognizable portrait; the other contains a portrait and a QR/contact identifier. Do not include them in a public release without the owner's review and consent. | 10/10 |
| 4 | MEDIUM | `app/services/poster_service.py` | 76–77 | The external image download has no explicit timeout or response-size cap, creating a resource-exhaustion risk when invoked. | 9/10 |

## Production and release blockers

- **Database architecture:** API dependencies use local SQLite for business operations. `DATABASE_URL` is used separately for cloud synchronization and Alembic. A public multi-device deployment therefore does not use PostgreSQL as its shared primary store; ephemeral local storage can lose data on restart and multiple instances will not share it.
- **Media storage and access:** Uploaded media is stored on the application filesystem. Production needs persistent/object storage. The existing Frontend uses direct image URLs while the Backend requires authentication for upload reads; the Frontend must send authenticated requests before these images can be displayed. No Frontend changes were made in this review.
- **Open registration:** Disable public signup or add an explicit production enrollment policy before exposing the API publicly.
- **Authorization:** Restrict expense mutations and manual stock adjustments to manager/admin roles, unless a documented business policy requires broader access.
- **Tracked personal-looking images:** Review and replace/exclude the two assets above before any public release. Removing them from a future revision does not remove them from prior Git history.
- **Face authentication:** `face_auth.py` is not mounted by `main.py`. It references a `face_encoding` model attribute that is not defined on `User`, and `numpy`/`face_recognition` are absent from `requirements.txt`. Treat this feature as unavailable until intentionally implemented and tested.
- **CORS:** Wildcard origins are rejected, but localhost origins are always included. Configure only the exact production Frontend origin in production.
- **Health/docs:** `/db-check`, `/docs`, and OpenAPI are public. `/db-check` reveals database/sync status; decide whether that operational detail should be public.
- **Migration immutability:** The existing root revision `99347df60445` is modified in the worktree to bootstrap a legacy schema. Existing deployed databases stamped at that revision will not rerun its changed body. Prefer a forward migration or a documented baseline strategy rather than silently changing a migration already in use.
- **Secrets:** `Backend/.env` is ignored and not tracked; `.env.example` contains placeholders. SQLite database and WAL/SHM files are ignored and were not tracked. No confirmed live credential was identified in the tracked source scan; this was not a comprehensive Git-history secret scan.

## Verification boundaries

- This review did not deploy the application, run migrations against PostgreSQL, or connect to Neon/any production database.
- The Alembic revisions form one visible linear chain ending at `d91a3c7e4b20`; PostgreSQL migration behavior still requires validation against a disposable, non-production PostgreSQL database.
- The Backend test suite was not run as part of this audit. In the preceding SQLite lock-fix work, the suite reported 60 passed and the isolated startup/database-check smoke test returned HTTP 200.
- At audit time, 101 Backend paths were already staged, with no Frontend paths staged. Other Backend and Frontend changes remained unstaged/untracked. No source changes were staged or committed as part of the audit.
