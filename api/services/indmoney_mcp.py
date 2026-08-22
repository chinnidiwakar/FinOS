"""
Direct MCP client for IndMoney's remote MCP server (https://mcp.indmoney.com/mcp).

No Claude/LLM involved: this is a plain MCP `tools/call` over the streamable-HTTP
transport, authenticated with a short-lived access_token minted from the
connections-table refresh_token (see api/services/indmoney_networth_sync.py).
Validated live against IndMoney's real OAuth metadata + dynamic client
registration endpoints (docs/ctx/connections.md) — the tool name and asset_type
argument match the same `networth_holdings` MCP tool documented in
docs/ctx/investments.md for the existing manual (Claude-conversation) workflow.
"""

from __future__ import annotations

import json
import logging

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

logger = logging.getLogger(__name__)

_MCP_URL = "https://mcp.indmoney.com/mcp"


def _parse_tool_result(result) -> list[dict]:
    """
    Extract the holdings list from a raw CallToolResult. Split out from
    _call_networth_holdings so it's unit-testable without mocking the MCP
    transport — this is the part that actually broke live (2026-08-06).
    """
    if result.isError:
        raise RuntimeError(f"indmoney MCP tool error: {result.content!r}")

    # Prefer structured content if the server provides it; otherwise the first
    # text content block is JSON.
    payload = getattr(result, "structuredContent", None)
    if payload is None:
        text_blocks = [b.text for b in result.content if getattr(b, "type", None) == "text"]
        if not text_blocks:
            raise RuntimeError(f"indmoney MCP tool returned no parseable content: {result.content!r}")
        payload = json.loads(text_blocks[0])

    # Confirmed live 2026-08-06: structuredContent wraps the real payload as a
    # JSON-encoded *string* under "result" (not documented anywhere) rather
    # than returning the parsed object directly — needs a second json.loads.
    if isinstance(payload, dict) and isinstance(payload.get("result"), str):
        payload = json.loads(payload["result"])

    if isinstance(payload, list):
        return payload
    holdings = payload.get("holdings")
    if holdings is None:
        raise RuntimeError(f"indmoney MCP tool response has no 'holdings' key: {payload!r}")
    return holdings


async def _call_networth_holdings(access_token: str, asset_type: str) -> list[dict]:
    async with streamablehttp_client(
        _MCP_URL, headers={"Authorization": f"Bearer {access_token}"}
    ) as (read, write, _get_session_id):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(
                "networth_holdings", {"asset_type": asset_type}
            )
    return _parse_tool_result(result)


async def fetch_us_stock_holdings(access_token: str) -> list[dict]:
    return await _call_networth_holdings(access_token, "US_STOCK")
