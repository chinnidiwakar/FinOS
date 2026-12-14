# Remediation Log — FinOS

**Audit Date:** 2026-12-14

| Finding ID | File Modified | Summary of Fix | Associated Test / Verification |
|---|---|---|---|
| SEC-001, SEC-003 | `api/core/deps.py` | Restricted `mcp_token` bearer auth to `GET`/`HEAD`/`OPTIONS` (`403` otherwise); added `is_active` check to `get_person_id` and `_require_admin_dep`. | `tests/api/test_mcp_token.py` (`test_mcp_token_is_read_only`, `test_disabled_person_mcp_token_rejected`) |
| SEC-003 | `api/routes/v1/ingest.py` | Added `person.is_active` check in `_resolve_ingest_person` (`403 Account disabled`). | Static review |
| SEC-005 | `api/routes/v1/auth.py` | Added `name` (1-100 chars) and `email` (<=254 chars) bounds on `/signup`; rotated Redis session token + cookie on `/change-password`. | Static review |
| BUG-001 | `api/routes/v1/persons.py` | Replaced raw `body: dict` + `bool(...)` coercion with `PersonUpdate` Pydantic model. | Static review |
| SEC-004 | `api/routes/v1/holdings.py` | Added 20 MB upload cap (`413`) and `.pdf` extension validation (`415`) to `/gold/upload-invoice` and `/nps/upload`. | Static review |
| SEC-004 | `api/routes/v1/sync.py` | Added 20 MB upload cap (`413` instead of silent truncation) and `.pdf` extension validation (`415`) to `/ppf-statement`. | Static review |
| SEC-006 | `api/routes/v1/insurance.py` | Derived `FileResponse` `media_type` from validated file extension instead of trusting client-supplied `doc.content_type`. | Static review |
| SEC-009 | `api/services/nps_nav.py` | Validated `scheme_code` characters and URL-encoded before calling `npsnav.in`. | Static review |
| BUG-002 | `api/schemas/categories.py`, `api/routes/v1/categories.py` | Added `pattern_type` and regex compilation validation to `CategoryRuleUpdate` and `patch_rule`. | `tests/api/test_config_and_auth_unit.py` (`test_category_rule_update_rejects_invalid_pattern_type_and_regex`) |
| BUG-003 | `parsers/worker.py`, `infra/compose/docker-compose.yml` | Validated `holding_id` UUID + `is_relative_to` in `_archive()`; removed `:ro` from `parser_input:/input` so `shutil.move` succeeds. | Static review |
| SEC-002 | `web/app/api/auth/force-logout/route.ts` | Sanitized `from` query param to relative paths only; stopped trusting `x-forwarded-host` header for redirect origin. | `npm run type-check`, `npm run lint` |
| SEC-007 | `web/app/(app)/mcp-connect/page.tsx` | Validated `redirect_uri` starts with `https://` or `http://` before assigning `window.location.href`. | `npm run type-check`, `npm run lint` |
| BUG-004 | `web/lib/api/index.ts` | Handled `204 No Content` in `f()` and routed `holdings.delete` and `counterparties.remove` through `f()`. | `npm run type-check`, `npm run lint` |
| SEC-008 | `web/next.config.ts` | Added `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and `Permissions-Policy` headers. | `npm run type-check`, `npm run lint` |
| SEC-008 | `infra/nginx/default.conf.template` | Added `server_tokens off`, `client_max_body_size 25m`, HSTS, security headers, and modern `ssl_ciphers`. | Static review |
