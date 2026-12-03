"""Unit tests for npsnav.in client, gold/silver pricing, and purchase accumulation."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from api.services.gold_price import apply_auto_valuation
from api.services.nps_nav import apply_nps_auto_valuation, resolve_scheme_code
from sync.precious_metals_sync import add_metal_purchase


@pytest.mark.asyncio
async def test_resolve_scheme_code_matches_hdfc_tier1_schemes():
    catalog = [
        {"scheme_code": "SM008018", "scheme_name": "NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER I DIRECT"},
        {"scheme_code": "SM008019", "scheme_name": "NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME C - TIER I DIRECT"},
        {"scheme_code": "SM008020", "scheme_name": "NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME G - TIER I DIRECT"},
    ]
    with patch("api.services.nps_nav.fetch_nps_schemes", return_value=catalog):
        assert await resolve_scheme_code("NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER I DIRECT") == "SM008018"
        assert await resolve_scheme_code("NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME C - TIER I DIRECT") == "SM008019"
        assert await resolve_scheme_code("NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME G - TIER I DIRECT") == "SM008020"


@pytest.mark.asyncio
async def test_apply_nps_auto_valuation_prices_units_times_nav():
    session = AsyncMock()
    h = SimpleNamespace(
        id=uuid4(),
        metadata_={"scheme_code": "SM008018", "units": 100.0},
    )
    nav_info = {
        "scheme_code": "SM008018",
        "nav": "52.50",
        "as_of": "2026-12-03",
        "returns": {"1Y": "14.20%"},
    }
    with patch("api.services.nps_nav.upsert_holding_valuation", new_callable=AsyncMock) as mock_val:
        val = await apply_nps_auto_valuation(session, h, nav_info=nav_info)
    assert val == Decimal("5250.00")
    assert h.metadata_["unit_price"] == 52.5
    assert h.metadata_["returns"] == {"1Y": "14.20%"}
    mock_val.assert_awaited_once_with(session, h.id, date(2026, 12, 3), Decimal("5250.00"), source="npsnav_api")


@pytest.mark.asyncio
async def test_gold_and_silver_auto_valuation_and_add_purchase():
    session = AsyncMock()
    h = SimpleNamespace(
        id=uuid4(),
        metadata_={"metal": "gold", "purity": "24K", "quantity_grams": 1.0, "invested_value": 5000.0},
    )
    with patch("api.services.gold_price.upsert_holding_valuation", new_callable=AsyncMock) as mock_val:
        val = await apply_auto_valuation(session, h, price_24k=Decimal("8000.00"))
    assert val == Decimal("8000.00")
    assert h.metadata_["unit_price"] == 8000.0
    mock_val.assert_awaited_once()

    with patch("sync.precious_metals_sync.apply_auto_valuation", new_callable=AsyncMock):
        await add_metal_purchase(session, h, Decimal("1.0"), Decimal("7000.00"))
    assert h.metadata_["quantity_grams"] == 2.0
    assert h.metadata_["invested_value"] == 12000.0
    assert h.metadata_["average_price"] == 6000.0
