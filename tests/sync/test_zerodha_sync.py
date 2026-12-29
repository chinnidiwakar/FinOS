"""Unit tests for Zerodha Kite Connect sync (stocks/ETFs vs Coin mutual funds & token expiry)."""

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from sync.zerodha_sync import ZerodhaTokenExpiredError, build_login_url, sync_zerodha


def test_build_login_url_includes_state_in_redirect_params():
    url = build_login_url("my_api_key", "state123")
    assert "https://kite.zerodha.com/connect/login?" in url
    assert "api_key=my_api_key" in url
    assert "state%3Dstate123" in url


@pytest.mark.asyncio
async def test_sync_zerodha_separates_stocks_and_mutual_funds_and_skips_zero_qty():
    pid = uuid4()
    session = AsyncMock()
    session.add = MagicMock()

    equity_payload = [
        {
            "tradingsymbol": "INFY",
            "exchange": "NSE",
            "isin": "INE009A01021",
            "quantity": 5,
            "t1_quantity": 0,
            "average_price": 1400.0,
            "last_price": 1500.0,
            "pnl": 500.0,
        },
        {
            "tradingsymbol": "SOLDSTOCK",
            "exchange": "NSE",
            "isin": "INE000000001",
            "quantity": 0,
            "t1_quantity": 0,
            "average_price": 100.0,
            "last_price": 120.0,
            "pnl": 0.0,
        },
    ]
    mf_payload = [
        {
            "folio": "12345678",
            "fund": "Parag Parikh Flexi Cap Fund Direct Growth",
            "tradingsymbol": "INF879O01027",
            "quantity": 100.0,
            "average_price": 60.0,
            "last_price": 75.0,
            "last_price_date": "2026-12-03",
        },
    ]

    async def fake_repo_get(db, person_id, connector, key):
        return {
            "api_key": "k_test",
            "api_secret": "s_test",
            "access_token": "tok_test",
        }.get(key)

    async def fake_kite_get(http, path, api_key, access_token):
        return equity_payload if path == "/portfolio/holdings" else mf_payload

    with (
        patch("api.repos.connector_settings.get", side_effect=fake_repo_get),
        patch("sync.zerodha_sync._kite_get", side_effect=fake_kite_get),
        patch("sync.zerodha_sync._find_equity_holding", return_value=None),
        patch("sync.zerodha_sync._find_mf_holding", return_value=None),
        patch(
            "sync.zerodha_sync.reconcile_provider_holdings",
            new_callable=AsyncMock,
            return_value={"deactivated": 0, "reactivated": 0},
        ),
        patch("sync.zerodha_sync.upsert_holding_valuation", new_callable=AsyncMock) as mock_val,
    ):
        result = await sync_zerodha(session, pid, as_of=date(2026, 12, 3))

    assert result["stocks_count"] == 1
    assert result["mf_count"] == 1
    assert result["created"] == 2
    assert result["skipped"] == 1
    added = [call.args[0] for call in session.add.call_args_list]
    assert {h.holding_type for h in added} == {"stock", "mutual_fund"}
    assert mock_val.await_count == 2


@pytest.mark.asyncio
async def test_sync_zerodha_clears_expired_token():
    pid = uuid4()
    session = AsyncMock()

    async def fake_repo_get(db, person_id, connector, key):
        return {"api_key": "k", "api_secret": "s", "access_token": "expired"}.get(key)

    with (
        patch("api.repos.connector_settings.get", side_effect=fake_repo_get),
        patch("api.repos.connector_settings.delete_keys", new_callable=AsyncMock) as mock_del,
        patch("sync.zerodha_sync._kite_get", side_effect=ZerodhaTokenExpiredError("expired")),
    ):
        with pytest.raises(ZerodhaTokenExpiredError):
            await sync_zerodha(session, pid)

    mock_del.assert_awaited_once_with(session, pid, "zerodha", ["access_token"])
