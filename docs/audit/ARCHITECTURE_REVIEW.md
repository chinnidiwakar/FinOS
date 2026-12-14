# Architecture Review — FinOS

**Audit Date:** 2026-12-14

---

## Overall Assessment

FinOS has a clean, modular architecture with clear boundaries:
- **Backend (`api/`):** FastAPI + SQLAlchemy 2 async + PostgreSQL 16 + Redis 7. Strict `person_id` scoping in `api/repos/*` and `api/routes/v1/*`.
- **Isolated Parser Worker (`parsers/worker.py`):** Runs in its own `parser-worker` container on a separate `parser-net` Docker bridge with **no database access**, communicating only via Redis (`finos:parsed_txns`).
- **MCP Sidecar (`api/mcp/http_server.py`):** Runs in its own container to isolate `starlette>=0.49` from FastAPI's `starlette<0.42`, delegating read-only queries to `api:8000/v1/*` via per-person `mcp_token`.
- **Frontend (`web/`):** Next.js 15 App Router with server-side session validation in `(app)/layout.tsx` and `/api/*` + `/v1/*` rewrites.

---

## Architectural Weaknesses & Recommendations

### 1. Unified Auth Dependency vs. Scoped Credentials (`api/core/deps.py`)
- **Observation:** `PersonID` (`get_person_id`) served both full-privilege browser sessions (`finos_session`) and agent tokens (`mcp_token`). Because `mcp_token` was not method-restricted, any endpoint using `PersonID` accidentally granted write/admin-like capabilities (e.g., OAuth consent approval, token rotation, data deletion) to read-only MCP tokens.
- **Action Taken:** Enforced read-only HTTP methods (`GET`/`HEAD`/`OPTIONS`) for `mcp_token` in `get_person_id`.
- **Future Recommendation:** Introduce a dedicated `SessionPersonID` dependency for sensitive account-management routes (OAuth approval, token rotation, password change) so even future read-only tokens or API keys cannot access them.

### 2. In-Process APScheduler Across Multiple Uvicorn Workers (`api/main.py`, `api/core/scheduler.py`)
- **Observation:** `api.Dockerfile` runs `uvicorn api.main:app --workers 2`, and each worker starts its own `AsyncIOScheduler` guarded by Redis `job_lock` (`SET NX EX`). If Redis is temporarily unreachable, `job_lock` fails open (`yield True`), causing both workers to execute scheduled jobs (including `demo_reset`, `gmail_ingest`, and `nightly_categorization`) concurrently.
- **Recommendation:** Move scheduled jobs to a dedicated single-replica `scheduler` / `worker` process (or `celery`/`arq` worker) rather than running APScheduler inside multi-worker Uvicorn processes.

### 3. Synchronous/Blocking `re.search` on Untrusted Regexes (`api/services/categorization.py`)
- **Observation:** User-created `CategoryRule` entries with `pattern_type="regex"` run via Python's `re.search` directly on the async event loop. A pathological regex can stall the worker.
- **Recommendation:** Enforce a pattern length/complexity limit or switch to `google-re2` for user-supplied regexes.

### 4. Raw `dict` Request Bodies in Admin Endpoints (`api/routes/v1/persons.py`)
- **Observation:** `PATCH /v1/persons/{person_id}` accepted `body: dict` instead of a Pydantic model, leading to `bool("false") == True` coercion bugs.
- **Action Taken:** Replaced with `PersonUpdate(BaseModel)`. Ensure all routes use explicit Pydantic schemas.

### 5. Duplicate Upload Validation Logic Across Routes
- **Observation:** File upload size/extension checks were implemented well in `statements.py` and `insurance_documents.py`, but omitted or subtly broken in `holdings.py` (`gold/upload-invoice`, `nps/upload`) and `sync.py` (`ppf-statement`).
- **Action Taken:** Added consistent 20 MB caps and `.pdf` extension checks to those three endpoints.
- **Recommendation:** Extract a shared `read_validated_upload(file, allowed_extensions, max_bytes)` helper in `api/core/` so future upload endpoints cannot miss size or extension checks.

### 6. Android Credential Storage (`android-app/finos-kmp/`)
- **Observation:** `TokenStore` uses unencrypted `SharedPreferences` and `AndroidManifest.xml` permits cleartext traffic globally.
- **Recommendation:** Migrate `TokenStore` to `EncryptedSharedPreferences` (Android) / Keychain (iOS) and configure `network_security_config.xml` to disallow cleartext traffic in release builds.
