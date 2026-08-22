"""
FinOS MCP server (Phase 1 — remote OAuth connector for claude.ai).

Runs as its own sidecar container (infra/docker/mcp.Dockerfile, the
`mcp-oauth` compose service) — separate from the main FastAPI app because
the `mcp` SDK's sse-starlette dependency needs starlette>=0.49, which
conflicts with FastAPI 0.115.5's starlette<0.42 pin (see docs/ctx/mcp.md).
It reuses api.repos.persons/api.repos.mcp_oauth/api.core.database directly
(same Postgres, verified fastapi-free at runtime — see
api/mcp/requirements-server.txt) and api/mcp/tools.py's tool implementations
verbatim, shared with the Phase 0 stdio server.

Reachable publicly at https://finos.arunsharma.me/mcp via web/next.config.ts's
rewrites() — no nginx changes needed, see docs/plans/mcp-server.md.

Env: DATABASE_URL, REDIS_URL, PUBLIC_BASE_URL (via api.core.config.settings,
same .env the main api container reads) plus FINOS_API_BASE_URL (default
http://api:8000, the Docker-internal address of the main FastAPI app that
api/mcp/tools.py calls).
"""

from __future__ import annotations

import uvicorn
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP

from api.core.config import settings
from api.mcp.oauth_provider import DEFAULT_SCOPE, FinOSOAuthProvider
from api.mcp.tools import INSTRUCTIONS, register_tools

ISSUER_URL = settings.public_base_url
RESOURCE_SERVER_URL = f"{settings.public_base_url}/mcp"

mcp = FastMCP(
    name="finos",
    instructions=INSTRUCTIONS,
    host="0.0.0.0",
    port=8010,
    streamable_http_path="/mcp",
    auth_server_provider=FinOSOAuthProvider(),
    auth=AuthSettings(
        issuer_url=ISSUER_URL,
        resource_server_url=RESOURCE_SERVER_URL,
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=[DEFAULT_SCOPE],
            default_scopes=[DEFAULT_SCOPE],
        ),
        revocation_options=RevocationOptions(enabled=True),
        required_scopes=[DEFAULT_SCOPE],
    ),
)
register_tools(mcp)

app = mcp.streamable_http_app()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8010, log_level="info" if not settings.debug else "debug")
