"""
FinOS MCP server (Phase 0 — local stdio, read-only).

Runs in its own isolated venv (api/mcp/.venv, see requirements.txt) — it is a
pure HTTP client of the already-running FastAPI app and never imports
anything from api/*, so it doesn't need or want the API's dependency set.
Tool implementations live in api/mcp/tools.py, shared with the Phase 1
remote OAuth HTTP server (api/mcp/http_server.py).

Auth: a per-person token (Settings → MCP Access on the web app, or
`GET /v1/mcp/token` with a session cookie) sent as `Authorization: Bearer
<token>` on every request — see api/core/deps.py::get_person_id. The token
alone resolves the person; there is no separate identity parameter, so a tool
can never be pointed at someone else's data by an argument.

Env vars:
  FINOS_MCP_TOKEN     required — the per-person token from Settings
  FINOS_API_BASE_URL  optional — default http://localhost:8000 (local dev,
                      talks to FastAPI directly). For prod data, set to
                      https://finos.arunsharma.me/api (routes through the
                      public Next.js rewrite — FastAPI's port 8000 is
                      Docker-internal only, not reachable directly).
"""

from __future__ import annotations

import sys
from pathlib import Path

# .mcp.json invokes this file directly by absolute path (not `-m`), so the
# repo root isn't on sys.path by default — add it so `api.mcp.tools` resolves.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from api.mcp.tools import INSTRUCTIONS, STATIC_TOKEN, register_tools  # noqa: E402

if not STATIC_TOKEN:
    print(
        "FINOS_MCP_TOKEN is not set. Get your token from FinOS → Settings → "
        "MCP Access, then set it in this server's env (see api/mcp/README.md).",
        file=sys.stderr,
    )
    sys.exit(1)

mcp = FastMCP(name="finos", instructions=INSTRUCTIONS)
register_tools(mcp)

if __name__ == "__main__":
    mcp.run()
