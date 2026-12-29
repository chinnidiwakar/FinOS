"""Connector holding reconciliation — retire positions a provider no longer reports.

Connector syncs upsert holdings for what the provider currently returns, but a
sold/closed position simply disappears from the payload. This module compares
the provider's authoritative payload against stored holdings after a *complete,
successful* sync and deactivates provider-owned positions that vanished, while
never touching manual/backup/other-provider rows.

Provenance
----------
``metadata["sources"]`` is the authoritative ordered list of providers that
have contributed to a holding. The legacy single ``metadata["source"]`` key is
kept as the most recent provider (and, for pre-``sources`` rows, is the
fallback provenance marker). ``merge_metadata(existing, new, provider)`` merges
fetched fields over existing metadata, preserves prior ``sources`` and appends
the current provider — so a holding synced by IndMoney then MFCentral keeps
both markers and stays active when either one stops reporting it.

Deactivation
------------
Only rows physically owned by the provider (provider marker present AND the
holding type is in that provider's allowed set) are considered. For rows not
seen in the latest payload: remove the provider from ``sources``; deactivate
(``is_active=False`` plus ``metadata["deactivated_reason"] = "missing_from_provider_sync"``)
only when no other provider remains. Rows the user deactivated themselves are
left inactive and their reason is not overwritten. A row deactivated by a sync
is reactivated automatically if the provider reports it again.

Safety guards
-------------
Reconciliation is skipped when:
  * the sync failed / was incomplete (caller passes ``complete=False``),
  * the payload contained malformed rows (``malformed=True``),
  * the payload was empty (``seen_count == 0`` — never wipe a whole provider's
    holdings from an empty/transient response),
  * the caller cannot scope the payload to a single provider connection
    (``single_connection=False``; providers with multiple per-person
    connections must scope by connection or skip reconciliation),
  * more than 50% of active provider-owned holdings would be deactivated in a
    non-trivial portfolio (>= 4 active holdings; small portfolios still
    reconcile so selling your only stock works).
"""

from __future__ import annotations

import logging
from typing import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding

logger = logging.getLogger(__name__)

DEACTIVATED_REASON = "missing_from_provider_sync"
MASS_DEACTIVATION_MIN_ACTIVE = 4
MASS_DEACTIVATION_RATIO = 0.5

# Holding types each connector is allowed to own. Rows of other types are never
# touched even if a (buggy/legacy) metadata marker names the provider.
PROVIDER_HOLDING_TYPES: dict[str, frozenset[str]] = {
    "groww": frozenset({"stock", "etf"}),
    "zerodha": frozenset({"stock", "etf", "mutual_fund"}),
    "indmoney": frozenset({"mutual_fund", "us_stock", "nps", "ppf"}),
    "cams_cas": frozenset({"mutual_fund"}),
    "mfcentral": frozenset({"mutual_fund"}),
}


# ── Pure provenance helpers ───────────────────────────────────────────────────

def _clean_sources(raw) -> list[str]:
    out: list[str] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            name = str(item).strip() if item is not None else ""
            if name and name not in out:
                out.append(name)
    return out


def provenance_sources(meta: dict | None) -> list[str]:
    """Ordered provider markers for a holding (explicit list first, legacy fallback)."""
    meta = meta or {}
    explicit = _clean_sources(meta.get("sources"))
    if explicit:
        return explicit
    legacy = meta.get("source")
    if isinstance(legacy, str) and legacy.strip():
        return [legacy.strip()]
    return []


def provider_in_sources(meta: dict | None, provider: str) -> bool:
    return provider in provenance_sources(meta)


def merge_metadata(existing: dict | None, new: dict | None, provider: str) -> dict:
    """Overlay freshly-synced fields on existing metadata, preserving provenance."""
    merged = dict(existing or {})
    merged.update(new or {})
    sources = provenance_sources(existing)
    if provider not in sources:
        sources.append(provider)
    merged["sources"] = sources
    merged["source"] = provider
    return merged


def remove_provider(meta: dict | None, provider: str) -> tuple[dict, list[str]]:
    """Drop ``provider`` from a holding's provenance; return (metadata, remaining)."""
    merged = dict(meta or {})
    sources = [s for s in provenance_sources(meta) if s != provider]
    merged["sources"] = sources
    if sources:
        legacy = merged.get("source")
        if legacy == provider or legacy not in sources:
            merged["source"] = sources[-1]
    # When no provider remains, keep the legacy source key for audit history;
    # ``sources: []`` is the authoritative "no provider remains" marker.
    return merged, sources


def holding_owned_by_provider(
    holding_type: str | None, meta: dict | None, provider: str
) -> bool:
    """True only when the provider marker exists and the type is allowed for it."""
    allowed = PROVIDER_HOLDING_TYPES.get(provider)
    if not allowed or (holding_type or "") not in allowed:
        return False
    return provider_in_sources(meta, provider)


# ── Pure completeness / safety helpers ────────────────────────────────────────

def reconcile_skip_reason(
    *,
    complete: bool = True,
    malformed: bool = False,
    seen_count: int = 0,
    single_connection: bool = True,
    payload_has_rows: bool | None = None,
) -> str | None:
    """Return a skip reason string, or None when reconciliation may proceed.

    ``payload_has_rows`` distinguishes "provider returned no rows at all"
    (empty payload → no-op guard) from "provider returned rows, but none are
    active positions" (e.g. Zerodha's explicit zero-quantity sold rows → reconcile).
    """
    if not complete:
        return "sync_incomplete"
    if malformed:
        return "malformed_rows"
    if payload_has_rows is False:
        return "empty_payload"
    if payload_has_rows is None and seen_count <= 0:
        return "empty_payload"
    if not single_connection:
        return "multiple_connections"
    return None


def should_reconcile(**kwargs) -> bool:
    return reconcile_skip_reason(**kwargs) is None


def mass_deactivation_blocked(
    to_deactivate: int,
    active_owned: int,
    *,
    min_active: int = MASS_DEACTIVATION_MIN_ACTIVE,
    ratio: float = MASS_DEACTIVATION_RATIO,
) -> bool:
    """Guard against a partial payload wiping most of a portfolio."""
    if active_owned <= 0 or active_owned < min_active:
        return False
    return (to_deactivate / active_owned) > ratio


# ── DB reconciliation ─────────────────────────────────────────────────────────

async def reconcile_provider_holdings(
    session: AsyncSession,
    person_id: UUID,
    *,
    provider: str,
    holding_types: Iterable[str],
    seen_holding_ids: Iterable[UUID],
    complete: bool = True,
    malformed: bool = False,
    single_connection: bool = True,
    payload_has_rows: bool | None = None,
) -> dict:
    """Reconcile one provider + holding-type scope after a successful sync.

    Returns counters ``{deactivated, reactivated, provenance_updated, skipped,
    skip_reason}``. Caller is responsible for having merged provenance onto
    every seen holding before calling this.
    """
    result = {
        "deactivated": 0,
        "reactivated": 0,
        "provenance_updated": 0,
        "skipped": False,
        "skip_reason": None,
    }
    seen = {hid for hid in seen_holding_ids if hid is not None}
    reason = reconcile_skip_reason(
        complete=complete,
        malformed=malformed,
        seen_count=len(seen),
        single_connection=single_connection,
        payload_has_rows=payload_has_rows,
    )
    if reason is not None:
        result["skipped"] = True
        result["skip_reason"] = reason
        logger.info(
            "holding reconcile skipped for person=%s provider=%s: %s",
            person_id, provider, reason,
        )
        return result

    allowed = PROVIDER_HOLDING_TYPES.get(provider, frozenset())
    scope = {t for t in holding_types if t in allowed}
    if not scope:
        result["skipped"] = True
        result["skip_reason"] = "invalid_scope"
        return result

    res = await session.execute(
        select(Holding).where(
            Holding.person_id == person_id,
            Holding.holding_type.in_(tuple(scope)),
        )
    )
    holdings = list(res.scalars().all())
    owned = [
        h for h in holdings
        if holding_owned_by_provider(h.holding_type, h.metadata_ or {}, provider)
    ]
    active_owned = [h for h in owned if h.is_active]
    missing = [h for h in owned if h.id not in seen]
    would_deactivate = [h for h in active_owned if h.id not in seen]

    if mass_deactivation_blocked(len(would_deactivate), len(active_owned)):
        result["skipped"] = True
        result["skip_reason"] = "mass_deactivation_guard"
        logger.warning(
            "holding reconcile skipped for person=%s provider=%s: would deactivate "
            "%d/%d active provider-owned holdings",
            person_id, provider, len(would_deactivate), len(active_owned),
        )
        return result

    for h in missing:
        old_meta = h.metadata_ or {}
        new_meta, remaining = remove_provider(old_meta, provider)
        if new_meta != old_meta:
            h.metadata_ = dict(new_meta)
            result["provenance_updated"] += 1
        # Deactivate only when no provider remains, and never overwrite a
        # user-initiated deactivation (which carries no sync reason).
        if not remaining and h.is_active:
            new_meta["deactivated_reason"] = DEACTIVATED_REASON
            h.metadata_ = dict(new_meta)
            h.is_active = False
            result["deactivated"] += 1

    for h in owned:
        if h.id not in seen:
            continue
        meta = h.metadata_ or {}
        # Reactivate only rows that THIS reconciliation previously deactivated.
        if not h.is_active and meta.get("deactivated_reason") == DEACTIVATED_REASON:
            new_meta = dict(meta)
            new_meta.pop("deactivated_reason", None)
            h.metadata_ = new_meta
            h.is_active = True
            result["reactivated"] += 1

    if result["deactivated"] or result["reactivated"] or result["provenance_updated"]:
        await session.commit()

    return result
