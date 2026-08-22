"""
MFCentral sync transform — canned-payload coverage using a real captured
response.

fixtures/mfcentral_getportfolio_response.json is a real, live
POST services.mfcentral.com/user/getportfolio response (captured 2026-08-02,
Arun's own account) — not synthesized. Locks in:
  - isDemat="Y" entries (Groww-owned ETF holdings) are excluded
  - folios sharing an ISIN (the two NIPPON INDIA LIQUID FUND folios) are
    NOT merged here — that's sync_cams_cas's job downstream (see
    tests/api/test_mfcentral_sync.py for the merged end-to-end result)
  - "KFIN" registrar normalizes to "KFINTECH" to match existing stored data
"""

import json
from pathlib import Path

import pytest

from sync.mfcentral_sync import _to_parsed_holdings

_FIXTURE = Path(__file__).parent.parent / "fixtures" / "mfcentral_getportfolio_response.json"


@pytest.fixture
def real_portfolio_response():
    return json.loads(_FIXTURE.read_text())


def test_excludes_demat_entries(real_portfolio_response):
    holdings = _to_parsed_holdings(real_portfolio_response)
    # Real response has 2 demat (ETF) entries mixed in with the 13 non-demat
    # scheme rows — confirmed via the source data these are TATSILV/MON100,
    # already synced as holding_type="etf" via Groww.
    assert all(h.isin != "INF277KA1984" for h in holdings)  # TATA SILVER ETF
    assert all(h.isin != "INF247L01AP3" for h in holdings)  # MOTILAL NASDAQ ETF


def test_extracts_all_non_demat_schemes(real_portfolio_response):
    holdings = _to_parsed_holdings(real_portfolio_response)
    # 13 scheme rows total in the fixture, 2 demat excluded → 13 remain here
    # (two of those share an ISIN — merging happens downstream, not here).
    assert len(holdings) == 13


def test_normalizes_kfin_registrar(real_portfolio_response):
    holdings = _to_parsed_holdings(real_portfolio_response)
    motilal = next(h for h in holdings if h.isin == "INF247L01445")
    assert motilal.registrar == "KFINTECH"
    aditya_birla = next(h for h in holdings if h.isin == "INF209KB1O82")
    assert aditya_birla.registrar == "CAMS"


def test_duplicate_isin_rows_carry_through_unmerged(real_portfolio_response):
    holdings = _to_parsed_holdings(real_portfolio_response)
    nippon_liquid = [h for h in holdings if h.isin == "INF204K01UN9"]
    assert len(nippon_liquid) == 2
    assert {h.folio_no for h in nippon_liquid} == {"499227741282", "499227741304"}


def test_parag_parikh_units_match_real_units(real_portfolio_response):
    # Cross-checked live against IndMoney/Groww for the same real account —
    # this exact figure (24715.908) is what confirmed our CAMS-sourced data
    # had gone stale by ~1111 units (see CLAUDE.md 2026-08-01).
    holdings = _to_parsed_holdings(real_portfolio_response)
    parag_parikh = next(h for h in holdings if h.isin == "INF879O01027")
    assert str(parag_parikh.units) == "24715.908"
