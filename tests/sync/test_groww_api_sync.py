"""
Groww LTP fetch — canned-payload coverage.

This module had zero tests before the 2026-07-08 audit (it's the third LTP
source in as many days: Groww API -> Yahoo v7 (401) -> Yahoo v8 -> Groww's own
charting web endpoint). Confirmed against a real live response that the
`minimal=true` mode returns `[timestamp, price]` pairs, NOT full OHLC candles
— so `candles[-1][1]` is the last price, not an "open" value as OHLC ordering
would otherwise suggest. This test locks that shape in with a canned payload
so a future response-format change fails loudly instead of silently.
"""

import httpx
import pytest

from sync.groww_api_sync import _build_portfolio_dict, _fetch_ltps_groww

_RealAsyncClient = httpx.AsyncClient  # captured before any monkeypatching


def _canned_response(request: httpx.Request) -> httpx.Response:
    sym = request.url.path.split("/")[-2]
    if sym == "RELIANCE":
        # Real shape from a live minimal=true response: [timestamp, price].
        return httpx.Response(200, json={"candles": [
            [1783504620, 1274.7],
            [1783504680, 1274.3],
            [1783504740, 1274.9],
        ]})
    if sym == "NOPRICE":
        return httpx.Response(200, json={"candles": []})
    return httpx.Response(500)


@pytest.fixture(autouse=True)
def _patch_httpx_client(monkeypatch):
    """Route httpx.AsyncClient() (no args, as _fetch_ltps_groww calls it) through
    the canned mock transport instead of hitting the real network."""
    transport = httpx.MockTransport(_canned_response)
    monkeypatch.setattr(httpx, "AsyncClient", lambda: _RealAsyncClient(transport=transport))


@pytest.mark.asyncio
async def test_fetch_ltps_uses_last_candles_price_field():
    ltp_map = await _fetch_ltps_groww(["RELIANCE"])
    # Last candle's price field (index 1) — 1274.9, not 1274.7 (the open of an
    # OHLC-shaped candle, which this endpoint's minimal mode does not return).
    assert ltp_map == {"RELIANCE": 1274.9}


@pytest.mark.asyncio
async def test_fetch_ltps_skips_symbols_with_no_candles():
    ltp_map = await _fetch_ltps_groww(["NOPRICE"])
    assert ltp_map == {}


@pytest.mark.asyncio
async def test_fetch_ltps_partial_failure_keeps_successful_symbols():
    ltp_map = await _fetch_ltps_groww(["RELIANCE", "NOPRICE"])
    assert ltp_map == {"RELIANCE": 1274.9}


def test_build_portfolio_dict_computes_current_value_from_ltp():
    holdings = [{"isin": "INE1", "trading_symbol": "RELIANCE", "quantity": 10, "average_price": 1000.0}]
    ltp_map = {"RELIANCE": 1274.9}
    portfolio = _build_portfolio_dict(holdings, ltp_map)
    assert portfolio["holdings"][0]["current_value"] == "12749.0"
    assert portfolio["holdings"][0]["invested_value"] == "10000.0"


def test_build_portfolio_dict_missing_ltp_yields_no_current_value():
    holdings = [{"isin": "INE2", "trading_symbol": "UNKNOWN", "quantity": 5, "average_price": 200.0}]
    portfolio = _build_portfolio_dict(holdings, ltp_map={})
    assert portfolio["holdings"][0]["current_value"] is None
