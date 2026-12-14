# Functional Bug Audit — FinOS

**Audit Date:** 2026-12-14  
**Scope:** Application logic, API contracts, frontend integration, database/worker reliability

---

## Confirmed Functional Bugs

### [BUG-001] MEDIUM — `PATCH /v1/persons/{person_id}` Coerces String `"false"` to `True`
- **Affected File:** `api/routes/v1/persons.py:20-38`
- **Description:** The endpoint accepted an untyped `body: dict` and executed `person.is_active = bool(body["is_active"])`. In Python, `bool("false")` and `bool("0")` evaluate to `True`, silently enabling an account instead of disabling it if a client sends a stringified boolean.
- **Root Cause:** Missing Pydantic request schema.
- **Implemented Fix:** Added `PersonUpdate(BaseModel)` with `is_active: bool | None = None` and updated `update_person` to use it.
- **Verification Status:** Fixed in code.

---

### [BUG-002] MEDIUM — `CategoryRuleUpdate` Bypassed `pattern_type` and `regex` Validation
- **Affected Files:** `api/schemas/categories.py:83-90`, `api/routes/v1/categories.py:46-52`
- **Description:** `CategoryRuleCreate` validated `pattern_type in {"contains", "exact", "regex"}` and compiled regexes, but `CategoryRuleUpdate` had no validators. Patching a rule to an invalid `pattern_type` or invalid regex succeeded at the API layer and caused silent rule failures or `re.error` warnings at categorization time.
- **Root Cause:** Validators were only defined on `CategoryRuleCreate`, and `patch_rule` did not validate combined `(pattern_type, pattern)` state when only one field was patched.
- **Implemented Fix:** Added `field_validator` and `model_validator` to `CategoryRuleUpdate` and added combined regex compilation check in `patch_rule` (`422` on invalid regex). Added unit test `test_category_rule_update_rejects_invalid_pattern_type_and_regex` in `tests/api/test_config_and_auth_unit.py`.
- **Verification Status:** Fixed in code; unit test added.

---

### [BUG-003] MEDIUM — `parser-worker` Mounted `/input` Read-Only While Archiving via `shutil.move`
- **Affected Files:** `infra/compose/docker-compose.yml:133`, `parsers/worker.py:102-106`
- **Description:** `docker-compose.yml` mounted `parser_input:/input:ro` (read-only), while `parsers/worker.py::_archive()` calls `shutil.move(str(pdf), dest / pdf.name)` to move processed files from `/input` to `/output/<holding_id>/`. In a running container, `shutil.move` across a `:ro` mount fails with `EROFS (Read-only file system)`, causing the worker to re-parse and re-enqueue the same PDF every 5 seconds in an infinite loop. Additionally, `holding_id` from `.meta.json` was joined to `OUTPUT_DIR` without UUID/path-traversal validation.
- **Root Cause:** Compose volume `:ro` flag conflicted with worker's move-on-complete design.
- **Implemented Fix:** Removed `:ro` from `parser_input:/input` in `infra/compose/docker-compose.yml`, and validated `holding_id` as a `uuid.UUID` with `is_relative_to(OUTPUT_DIR.resolve())` in `parsers/worker.py::_archive`.
- **Verification Status:** Fixed in code.

---

### [BUG-004] LOW — `holdings.delete` and `counterparties.remove` Bypassed Client 401 Session-Expiry Handling
- **Affected File:** `web/lib/api/index.ts:61-63, 121-123`
- **Description:** Both methods used raw `fetch()` instead of the shared `f()` wrapper. On a `401` (expired session), they threw `Error("401")` instead of redirecting to `/api/auth/force-logout`, and they omitted `opts.sessionCookie` if called server-side.
- **Root Cause:** `f()` unconditionally called `res.json()`, which fails on `204 No Content` responses.
- **Implemented Fix:** Updated `f()` to return `undefined` on `res.status === 204` and routed `holdings.delete` and `counterparties.remove` through `f()`.
- **Verification Status:** Fixed and verified via `npm run type-check` and `npm run lint`.

---

### [BUG-005] LOW — `logout` Cookie Deletion Missing `path` / `httponly` Attributes
- **Affected File:** `api/routes/v1/auth.py:182-189`
- **Description:** `response.delete_cookie(COOKIE_NAME)` uses default attributes; if `secure` or `samesite` were set on login, some browsers/proxies are stricter when clearing cookies unless matching attributes are used (note: FastAPI/Starlette sets `path="/"` by default, which matches `_set_session_cookie`).
- **Status:** Informational / low risk.
