"""
Shared MCP tool implementations — used by both the Phase 0 stdio server
(api/mcp/server.py) and the Phase 1 remote OAuth HTTP server
(api/mcp/http_server.py). Every tool is a thin httpx GET against an existing
`/v1/*` route; no business logic lives here, it all stays in api/routes/v1/*.

Phase 0 supplies one static per-person token via FINOS_MCP_TOKEN (set for the
whole process). Phase 1 has no static token: each request carries its own
OAuth access token (mcp.server.auth.middleware.auth_context.get_access_token()),
whose `subject` was set to the FinOS person_id at grant-mint time
(api/mcp/oauth_provider.py). The credential actually used to call `/v1/*` is
still that person's Phase-0 mcp_token (api.repos.persons.ensure_mcp_token) —
resolved lazily via a DB session — so the two credential spaces (OAuth grant
vs. local mcp_token) stay independently revocable and there is exactly one
query path, not two. The DB/repo imports below are function-local so that
Phase 0's isolated venv (mcp[cli]+httpx only, see requirements.txt) never
needs sqlalchemy/asyncpg installed — that branch only executes when an OAuth
access token is actually present, which never happens in stdio mode.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP

STATIC_TOKEN = os.environ.get("FINOS_MCP_TOKEN")
BASE_URL = os.environ.get("FINOS_API_BASE_URL", "http://localhost:8000").rstrip("/")

INSTRUCTIONS = (
    "Read-only access to one person's FinOS personal-finance data: "
    "net worth, transactions, spend, bills, investments, recurring "
    "subscriptions, and the income/spend reconciliation bridge. "
    "All amounts are INR (₹). Dates are ISO 8601 (YYYY-MM-DD). "
    "'Spend' figures always exclude transfers, credit-card payments, and "
    "investment moves — those are real money movement but not spend."
)

_client = httpx.AsyncClient(base_url=f"{BASE_URL}/v1", timeout=30.0)


async def _token_for_request() -> str:
    """Resolve the FinOS mcp_token to use for this call. Phase 1 (OAuth)
    calls arrive with a per-request access token in context; Phase 0 (stdio)
    calls never have one and fall back to the process-wide static token."""
    access_token = get_access_token()
    if access_token is not None:
        from api.core.database import AsyncSessionLocal
        from api.repos import mcp_oauth as oauth_repo
        from api.repos import persons as persons_repo

        async with AsyncSessionLocal() as session:
            grant = await oauth_repo.get_grant_by_access_token(session, access_token.token)
            if grant is None or grant.revoked_at is not None:
                raise PermissionError("This FinOS connection has been revoked.")
            await oauth_repo.touch_last_used(session, grant)
            return await persons_repo.ensure_mcp_token(session, grant.person_id)

    if STATIC_TOKEN:
        return STATIC_TOKEN

    raise RuntimeError(
        "No FinOS credential available: FINOS_MCP_TOKEN is unset and this "
        "request carries no OAuth access token."
    )


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    params = {k: v for k, v in (params or {}).items() if v is not None}
    token = await _token_for_request()
    resp = await _client.get(path, params=params, headers={"Authorization": f"Bearer {token}"})
    resp.raise_for_status()
    return resp.json()


async def get_dashboard_summary() -> dict:
    """Net worth, last-12-months income/spend chart, this-month cash flow,
    account balances, and the 10 most recent transactions across all
    accounts."""
    return await _get("/dashboard/summary")


async def get_investments_portfolio() -> dict:
    """Full investment portfolio (stocks, ETFs, mutual funds, US stocks,
    PPF, NPS, gold): per-holding and per-type current value, invested
    amount, P&L, and returns %. Holdings with no cost basis on file (PPF,
    gold, manually-added NPS) contribute to current value but are excluded
    from P&L/returns — see `tracks_returns` per type."""
    return await _get("/investments/portfolio")


async def search_transactions(
    account_id: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    search: str | None = None,
    needs_review: bool = False,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    """Search the transaction ledger (every type — spend, income,
    transfers, CC payments, investments). `search` matches the raw bank
    description text. `from_date`/`to_date` are YYYY-MM-DD. `needs_review`
    filters to transactions the categorizer is unsure about. Returns
    `{items, total, page, page_size}`."""
    return await _get(
        "/transactions",
        {
            "account_id": account_id,
            "from_date": from_date,
            "to_date": to_date,
            "search": search,
            "needs_review": needs_review,
            "page": page,
            "page_size": page_size,
        },
    )


async def get_spend_summary(month: str) -> dict:
    """Income vs. spend for one calendar month, by category, with deltas
    vs. the previous month. `month` is YYYY-MM. Excludes transfers/CC
    payments/investment moves from both income and spend."""
    return await _get("/spend/summary", {"month": month})


async def get_spend_breakdown(
    month: str,
    group_by: str = "merchant",
    category: str | None = None,
    limit: int = 10,
) -> list:
    """Top merchants or subcategories by spend for one month. `month` is
    YYYY-MM, `group_by` is "merchant" or "subcategory". Pass `category` to
    drill into one category's merchants."""
    return await _get(
        "/spend/breakdown",
        {"month": month, "group_by": group_by, "category": category, "limit": limit},
    )


async def get_bills(kind: str | None = None, status: str | None = None) -> dict:
    """Bills/reminders — open bills plus anything settled in the last 30
    days, each with a derived `display_status` (overdue/due_soon/upcoming/
    paid/dismissed) and `days_until_due`. Pass `status` to filter client-side
    to one of those; pass `kind` to filter by bill type (e.g. "credit_card").
    Returns `{summary: {open_count, overdue_count, overdue_total, ...},
    items: [...]}`."""
    items, summary = await _get("/bills", {"kind": kind}), await _get("/bills/summary")
    if status:
        items = [b for b in items if b.get("display_status") == status]
    return {"summary": summary, "items": items}


async def get_recurring_series() -> dict:
    """Detected recurring series: `active` (confirmed/auto-detected, currently
    live) and `candidates` (awaiting user confirmation). Each series carries
    `direction` — "expense" for subscriptions/bills/SIPs and "income" for
    recurring credits such as salary, pension or rent received."""
    return await _get("/recurring")


async def get_reconciliation_bridge(from_date: str, to_date: str) -> dict:
    """Income → spend → net-savings bridge for a date range, cross-checked
    against actual account balance changes — the audit trail for "does the
    math add up." `from_date`/`to_date` are YYYY-MM-DD. Flags
    `suspicious_transfers`: transfer-type transactions with no matching
    opposite leg on another of the person's accounts (the defect class that
    hid ₹66k+₹1L of real spend behind blanket "Transfer" rules in the
    past — see docs/ctx/reconciliation.md)."""
    return await _get("/reconciliation/summary", {"from": from_date, "to": to_date})


def register_tools(mcp: FastMCP) -> None:
    """Register every tool above onto a caller-constructed FastMCP instance.
    Tools aren't decorated at module scope because Phase 0 and Phase 1 each
    construct their own differently-configured FastMCP instance (Phase 1
    adds `auth=`/`auth_server_provider=`) — this is the one shared
    registration point for both."""
    for fn in (
        get_dashboard_summary,
        get_investments_portfolio,
        search_transactions,
        get_spend_summary,
        get_spend_breakdown,
        get_bills,
        get_recurring_series,
        get_reconciliation_bridge,
    ):
        mcp.tool()(fn)
