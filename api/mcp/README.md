# FinOS MCP server

Read-only MCP access to one person's FinOS data — net worth, transactions,
spend, bills, investments, recurring subscriptions, reconciliation. Lets an
MCP client (Claude Code, Claude Desktop) answer questions like "what did I
spend on food this month" directly, without opening the web app.

Full design/rationale: `docs/plans/mcp-server.md`. Runtime details: `docs/ctx/mcp.md`.

## Setup

1. **Get your token**: FinOS web app → Settings → MCP Access → copy the
   token (or `GET /v1/mcp/token` with a session cookie). It mints lazily on
   first view.
2. **Install the isolated venv** (separate from `api/.venv` — see the
   comment atop `requirements.txt` for why):
   ```
   python3 -m venv api/mcp/.venv
   api/mcp/.venv/bin/pip install -r api/mcp/requirements.txt
   ```
3. **Register it** in `.mcp.json` (project) or `~/.claude/mcp.json` (user):
   ```json
   {
     "mcpServers": {
       "finos": {
         "command": "/absolute/path/to/finos/api/mcp/.venv/bin/python",
         "args": ["/absolute/path/to/finos/api/mcp/server.py"],
         "env": {
           "FINOS_MCP_TOKEN": "<your token>",
           "FINOS_API_BASE_URL": "http://localhost:8000"
         }
       }
     }
   }
   ```
   For prod data instead of local dev data, set `FINOS_API_BASE_URL` to
   `https://finos.arunsharma.me/api` (routes through the public Next.js
   rewrite — port 8000 is Docker-internal only, not reachable directly).

Don't commit a real token into a checked-in `.mcp.json` — treat it like any
other credential in this repo.

## Tools

`get_dashboard_summary`, `get_investments_portfolio`, `search_transactions`,
`get_spend_summary`, `get_spend_breakdown`, `get_bills`,
`get_recurring_series`, `get_reconciliation_bridge` — each is a thin wrapper
over one existing `GET /v1/*` route; see `server.py` docstrings for exact
parameters. No business logic lives here.

## Revoking access

Settings → MCP Access → Regenerate key. The old token stops working
immediately; update any `.mcp.json` using it.

## Remote connector (claude.ai) — Phase 1

If you want to ask Claude about your FinOS data from claude.ai directly
(not just Claude Code/Desktop with a local `.mcp.json`), FinOS can also be
registered as a **remote custom MCP connector**, the same way the Groww/
IndMoney connectors work in your claude.ai account:

1. In claude.ai → Settings → Connectors → Add custom connector.
2. Server URL: `https://finos.arunsharma.me/mcp`.
3. claude.ai registers itself automatically (dynamic client registration) and
   redirects you to log into FinOS if needed, then to a consent screen
   ("Claude wants to connect to your FinOS data") — approve it.
4. Done. Ask Claude things like "what's my net worth" or "what did I spend
   on food this month" directly from claude.ai.

This is a separate credential from the `FINOS_MCP_TOKEN` above — revoking
one never affects the other. Manage connected apps at Settings → Connected
Apps (disconnect any app instantly).

Full design/runtime reference: `docs/ctx/mcp.md`. This path is served by a
separate `mcp-oauth` sidecar container (not the main API), since the `mcp`
SDK's OAuth-server code needs a newer `starlette` than FastAPI tolerates.
