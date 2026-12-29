"""Connector holding reconciliation: pure provenance/completeness tests + DB cases."""

import uuid
from datetime import date

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.services.holding_reconcile import (
    DEACTIVATED_REASON,
    holding_owned_by_provider,
    mass_deactivation_blocked,
    merge_metadata,
    provenance_sources,
    reconcile_provider_holdings,
    reconcile_skip_reason,
    remove_provider,
    should_reconcile,
)


# ── pure provenance tests ─────────────────────────────────────────────────────

def test_merge_metadata_preserves_prior_sources_and_legacy_source():
    meta = merge_metadata({}, {"isin": "INE1", "source": "groww"}, "groww")
    assert meta["sources"] == ["groww"]
    assert meta["source"] == "groww"

    meta2 = merge_metadata(meta, {"units": 10, "source": "indmoney"}, "indmoney")
    assert meta2["sources"] == ["groww", "indmoney"]
    assert meta2["source"] == "indmoney"
    assert meta2["isin"] == "INE1"
    assert meta2["units"] == 10


def test_merge_metadata_uses_legacy_source_as_fallback_provenance():
    legacy = {"source": "zerodha", "trading_symbol": "INFY"}
    assert provenance_sources(legacy) == ["zerodha"]
    merged = merge_metadata(legacy, {"quantity": 1}, "zerodha")
    assert merged["sources"] == ["zerodha"]


def test_remove_provider_keeps_other_sources_and_updates_legacy():
    meta = {
        "sources": ["indmoney", "mfcentral"],
        "source": "mfcentral",
        "isin": "INF1",
    }
    new_meta, remaining = remove_provider(meta, "mfcentral")
    assert remaining == ["indmoney"]
    assert new_meta["sources"] == ["indmoney"]
    assert new_meta["source"] == "indmoney"
    assert new_meta["isin"] == "INF1"


def test_remove_last_provider_marks_no_remaining():
    meta = {"sources": ["groww"], "source": "groww"}
    new_meta, remaining = remove_provider(meta, "groww")
    assert remaining == []
    assert new_meta["sources"] == []
    # legacy source retained for audit/fallback
    assert new_meta["source"] == "groww"


def test_holding_owned_by_provider_requires_marker_and_allowed_type():
    groww_meta = {"sources": ["groww"]}
    assert holding_owned_by_provider("stock", groww_meta, "groww") is True
    assert holding_owned_by_provider("etf", groww_meta, "groww") is True
    assert holding_owned_by_provider("mutual_fund", groww_meta, "groww") is False

    manual = {"source": "manual"}
    assert holding_owned_by_provider("stock", manual, "groww") is False
    assert holding_owned_by_provider("stock", {}, "groww") is False

    legacy_zerodha = {"source": "zerodha"}
    assert holding_owned_by_provider("stock", legacy_zerodha, "zerodha") is True
    assert holding_owned_by_provider("stock", legacy_zerodha, "groww") is False

    mf_meta = {"sources": ["indmoney", "mfcentral"]}
    assert holding_owned_by_provider("mutual_fund", mf_meta, "mfcentral") is True
    assert holding_owned_by_provider("mutual_fund", mf_meta, "cams_cas") is False


# ── pure completeness / mass-ratio tests ──────────────────────────────────────

@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"complete": False, "seen_count": 3}, "sync_incomplete"),
        ({"malformed": True, "seen_count": 3}, "malformed_rows"),
        ({"seen_count": 0}, "empty_payload"),
        ({"single_connection": False, "seen_count": 3}, "multiple_connections"),
        ({"seen_count": 3}, None),
        # Authoritative payload with only sold rows (seen_count 0) may reconcile.
        ({"seen_count": 0, "payload_has_rows": True}, None),
        ({"seen_count": 0, "payload_has_rows": False}, "empty_payload"),
    ],
)
def test_reconcile_skip_reason_matrix(kwargs, expected):
    assert reconcile_skip_reason(**kwargs) == expected
    assert should_reconcile(**kwargs) is (expected is None)


def test_mass_deactivation_guard_ratio_and_small_portfolio_exemption():
    assert mass_deactivation_blocked(3, 4) is True       # 75% of 4
    assert mass_deactivation_blocked(2, 4) is False      # 50% is not > 50%
    assert mass_deactivation_blocked(1, 1) is False      # small portfolio allowed
    assert mass_deactivation_blocked(2, 2) is False      # < min_active
    assert mass_deactivation_blocked(0, 10) is False


# ── DB-backed reconciliation ──────────────────────────────────────────────────

@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Reconcile Tester")
    db_session.add(p)
    await db_session.commit()
    return p


def _holding(person_id, *, holding_type="stock", nickname="H", is_active=True, metadata=None):
    return Holding(
        id=uuid.uuid4(),
        person_id=person_id,
        holding_type=holding_type,
        nickname=nickname,
        currency="INR",
        is_asset=True,
        is_active=is_active,
        metadata_=metadata or {},
    )


async def test_reconcile_deactivates_missing_provider_holding(db_session, person):
    gone = _holding(person.id, nickname="Sold", metadata={"sources": ["groww"], "source": "groww"})
    kept = _holding(person.id, nickname="Held", metadata={"sources": ["groww"], "source": "groww"})
    db_session.add_all([gone, kept])
    await db_session.commit()

    res = await reconcile_provider_holdings(
        db_session, person.id,
        provider="groww", holding_types=("stock", "etf"),
        seen_holding_ids={kept.id},
    )
    await db_session.refresh(gone)
    await db_session.refresh(kept)

    assert res["deactivated"] == 1
    assert gone.is_active is False
    assert gone.metadata_["deactivated_reason"] == DEACTIVATED_REASON
    assert "groww" not in gone.metadata_["sources"]
    assert kept.is_active is True


async def test_cross_source_row_stays_active_when_other_provider_remains(db_session, person):
    shared = _holding(
        person.id, holding_type="mutual_fund", nickname="Cross",
        metadata={"sources": ["indmoney", "mfcentral"], "source": "mfcentral"},
    )
    other = _holding(
        person.id, holding_type="mutual_fund", nickname="MF2",
        metadata={"sources": ["mfcentral"], "source": "mfcentral"},
    )
    db_session.add_all([shared, other])
    await db_session.commit()

    res = await reconcile_provider_holdings(
        db_session, person.id,
        provider="mfcentral", holding_types=("mutual_fund",),
        seen_holding_ids={other.id},
    )
    await db_session.refresh(shared)
    assert res["deactivated"] == 0
    assert shared.is_active is True
    assert shared.metadata_["sources"] == ["indmoney"]
    assert shared.metadata_["source"] == "indmoney"


async def test_empty_payload_reconcile_is_noop(db_session, person):
    h = _holding(person.id, metadata={"sources": ["groww"], "source": "groww"})
    db_session.add(h)
    await db_session.commit()

    res = await reconcile_provider_holdings(
        db_session, person.id,
        provider="groww", holding_types=("stock", "etf"),
        seen_holding_ids=set(),
    )
    await db_session.refresh(h)
    assert res["skipped"] is True
    assert res["skip_reason"] == "empty_payload"
    assert h.is_active is True


async def test_manual_rows_untouched_by_provider_reconcile(db_session, person):
    manual = _holding(person.id, nickname="My stock", metadata={"source": "manual"})
    provider = _holding(person.id, nickname="Groww stock", metadata={"sources": ["groww"], "source": "groww"})
    db_session.add_all([manual, provider])
    await db_session.commit()

    await reconcile_provider_holdings(
        db_session, person.id,
        provider="groww", holding_types=("stock", "etf"),
        seen_holding_ids={provider.id},
    )
    await db_session.refresh(manual)
    assert manual.is_active is True
    assert manual.metadata_ == {"source": "manual"}


async def test_sync_deactivated_row_reactivates_only_when_sync_reason(db_session, person):
    sync_dead = _holding(
        person.id, nickname="Sync dead", is_active=False,
        metadata={"sources": [], "source": "groww", "deactivated_reason": DEACTIVATED_REASON},
    )
    user_dead = _holding(
        person.id, nickname="User dead", is_active=False,
        metadata={"sources": ["groww"], "source": "groww"},
    )
    seen_other = _holding(person.id, nickname="Alive", metadata={"sources": ["groww"], "source": "groww"})
    db_session.add_all([sync_dead, user_dead, seen_other])
    await db_session.commit()

    res = await reconcile_provider_holdings(
        db_session, person.id,
        provider="groww", holding_types=("stock", "etf"),
        seen_holding_ids={sync_dead.id, user_dead.id, seen_other.id},
    )
    await db_session.refresh(sync_dead)
    await db_session.refresh(user_dead)

    assert res["reactivated"] == 1
    assert sync_dead.is_active is True
    assert "deactivated_reason" not in sync_dead.metadata_
    # User-deactivated row is never auto-reactivated.
    assert user_dead.is_active is False


async def test_mass_deactivation_guard_skips_partial_payload(db_session, person):
    holdings = [
        _holding(person.id, nickname=f"H{i}", metadata={"sources": ["groww"], "source": "groww"})
        for i in range(4)
    ]
    db_session.add_all(holdings)
    await db_session.commit()

    # Only 1 of 4 reported -> 3/4 would be removed -> guard skips.
    res = await reconcile_provider_holdings(
        db_session, person.id,
        provider="groww", holding_types=("stock", "etf"),
        seen_holding_ids={holdings[0].id},
    )
    assert res["skipped"] is True
    assert res["skip_reason"] == "mass_deactivation_guard"
    for h in holdings:
        await db_session.refresh(h)
        assert h.is_active is True


# ── connector integration guards (DB) ────────────────────────────────────────

async def test_zerodha_zero_qty_deactivates_but_malformed_payload_skips(db_session, person, monkeypatch):
    from sync.zerodha_sync import sync_zerodha

    sold = _holding(
        person.id, nickname="SOLD", metadata={"sources": ["zerodha"], "source": "zerodha"},
    )
    db_session.add(sold)
    await db_session.commit()

    async def fake_repo_get(db, person_id, connector, key):
        return {"api_key": "k", "api_secret": "s", "access_token": "tok"}.get(key)

    equity_zero = [{
        "tradingsymbol": "SOLD", "exchange": "NSE", "isin": "INE000000001",
        "quantity": 0, "t1_quantity": 0, "average_price": 100.0, "last_price": 120.0, "pnl": 0.0,
    }]

    async def fake_kite_get(http, path, api_key, access_token):
        return equity_zero if path == "/portfolio/holdings" else []

    monkeypatch.setattr("api.repos.connector_settings.get", fake_repo_get)
    monkeypatch.setattr("sync.zerodha_sync._kite_get", fake_kite_get)

    await sync_zerodha(db_session, person.id, as_of=date(2026, 12, 3))
    await db_session.refresh(sold)
    assert sold.is_active is False
    assert sold.metadata_["deactivated_reason"] == DEACTIVATED_REASON

    # Reactivate for the malformed-payload check.
    sold.is_active = True
    sold.metadata_ = {"sources": ["zerodha"], "source": "zerodha"}
    db_session.add(sold)
    await db_session.commit()

    equity_malformed = [
        equity_zero[0],
        {"tradingsymbol": "", "isin": "", "quantity": 5},  # malformed -> blocks reconcile
    ]

    async def fake_kite_get_bad(http, path, api_key, access_token):
        return equity_malformed if path == "/portfolio/holdings" else []

    monkeypatch.setattr("sync.zerodha_sync._kite_get", fake_kite_get_bad)
    await sync_zerodha(db_session, person.id, as_of=date(2026, 12, 4))
    await db_session.refresh(sold)
    assert sold.is_active is True


async def test_mfcentral_empty_payload_does_not_deactivate(db_session, person, monkeypatch):
    from api.repos import connector_settings as repo
    from sync.mfcentral_sync import sync_mfcentral

    h = _holding(
        person.id, holding_type="mutual_fund", nickname="Fund",
        metadata={"sources": ["mfcentral"], "source": "mfcentral", "isin": "INF1"},
    )
    db_session.add(h)
    await db_session.commit()
    await repo.set_many(db_session, person.id, "mfcentral", {
        "pan": "PANXYZ789K", "bearer_token": "tok", "req_id": "1", "mobile": "+919999999999",
    })

    async def fake_fetch(pan, mobile, token, req_id):
        return {"ok": True, "data": {"data": []}}

    monkeypatch.setattr("api.services.mfcentral_token.fetch_via_token", fake_fetch)
    result = await sync_mfcentral(db_session, person.id)
    await db_session.refresh(h)

    assert result["ok"] is True
    assert result["created"] == 0
    assert h.is_active is True
