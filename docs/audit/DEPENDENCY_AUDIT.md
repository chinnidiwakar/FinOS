# Dependency & Supply-Chain Audit — FinOS

**Audit Date:** 2026-12-14  
**Manifests Reviewed:** `api/requirements.txt`, `parsers/requirements.txt`, `api/mcp/requirements.txt`, `api/mcp/requirements-server.txt`, `web/package.json`, `web/package-lock.json`, `android-app/finos-kmp/gradle/libs.versions.toml`, `infra/docker/*.Dockerfile`, `infra/compose/docker-compose.yml`

---

## Python Dependencies

| Manifest | Key Packages & Versions | Observations |
|---|---|---|
| `api/requirements.txt` | `fastapi==0.115.5`, `uvicorn[standard]==0.32.1`, `sqlalchemy[asyncio]==2.0.36`, `pydantic==2.10.3`, `cryptography==48.0.0`, `argon2-cffi==23.1.0`, `httpx==0.28.0`, `slowapi==0.1.9`, `growwapi>=0.1.0` | All core packages pinned except `growwapi>=0.1.0` (unbounded `>=`, supply-chain/reproducibility risk). |
| `api/requirements.txt` (deprecated SDK) | `google-generativeai==0.8.3` | `google-generativeai` is Google's legacy Gemini Python SDK (superseded by `google-genai`). Plan migration to `google-genai` when touching Gemini categorization. |
| `parsers/requirements.txt` | `pdfplumber==0.11.4`, `camelot-py[cv]==0.11.0`, `pandas==2.2.3`, `openpyxl==3.1.5`, `redis[hiredis]==5.2.0` | Pinned cleanly. Isolated in `parser-worker` container with unprivileged `parser` user. |
| `api/mcp/requirements.txt` | `mcp[cli]==1.28.1`, `httpx==0.28.1` | Intentionally isolated from `api/requirements.txt` due to `starlette` version conflict (`fastapi==0.115.5` pins `<0.42`, `mcp` pulls `>=0.49`). |

### Notes on Automated Vulnerability Scanning
- `pip-audit` and `bandit` were not available in the offline sandbox environment.
- **Recommendation:** Run `pip-audit -r api/requirements.txt -r parsers/requirements.txt -r api/mcp/requirements.txt` and `bandit -r api/ parsers/ sync/` in CI (`.github/workflows/ci.yml`).
- Pin `growwapi==<exact_version>` in `api/requirements.txt` to prevent unexpected breaking changes or supply-chain drift.

---

## Node.js / Frontend Dependencies (`web/package.json`)

- **Framework:** `next: 15.1.0`, `react: ^19.0.0`, `react-dom: ^19.0.0`, `typescript: ^5`, `eslint: ^9`.
- **Lockfile:** `web/package-lock.json` is present and CI uses `npm ci`.
- **Audit Tooling:** `npm audit --prefix web` could not reach `registry.npmjs.org` because network access is disabled in the sandbox (`ENOTFOUND registry.npmjs.org`).
- **Recommendation:** Run `npm audit --prefix web` and `trivy fs .` in CI or a networked environment to check for advisories against `next@15.1.0` and transitive dependencies.

---

## Container Base Images (`infra/docker/*.Dockerfile` & `infra/compose/docker-compose.yml`)

| Service | Base Image | Pinning & Privilege Status |
|---|---|---|
| `db` | `postgres:16-alpine` | Major-version tag (not digest-pinned). Loopback-only (`127.0.0.1:5432`). |
| `redis` | `redis:7-alpine` | Major-version tag (not digest-pinned). Loopback-only (`127.0.0.1:6379`). Password-protected (`--requirepass`). |
| `api` | `python:3.12-slim` | Runs as `root`; installs Playwright + Chromium. |
| `mcp-oauth` | `python:3.12-slim` | Runs as `root`. |
| `parser-worker` | `python:3.12-slim` | Drops to `USER parser` (UID 1000) — good. |
| `web` | `node:20-alpine` | Runs as `root` (`npm start`). |

**Recommendations:**
1. Add non-root `USER` directives to `api.Dockerfile`, `mcp.Dockerfile`, and `web.Dockerfile`.
2. Pin container base images by SHA256 digest in production or enable Dependabot/Renovate for base image updates.
3. Add `pip-audit` and `npm audit --audit-level=high` to `.github/workflows/ci.yml`.
