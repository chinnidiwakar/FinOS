"""
MFCentral sync — turns the getportfolio JSON response (see
api/services/mfcentral_token.py for how MFCentral's token-not-cookie session
actually works) into the same ParsedMFHolding shape parsers/cams_cas_pdf.py
already produces, then hands it to the unchanged sync_cams_cas. Folios
sharing an ISIN (the same fund held across multiple accounts) are merged
there exactly as they are for the CAMS-mailback path.

isDemat="Y" entries are skipped: those are ETF/stock holdings already
synced as holding_type="etf"/"stock" via the Groww connector (confirmed —
the two Demat entries seen live were TATSILV and MON100, both already
present as Groww-sourced ETF holdings). Syncing them here too would create
duplicates of data a different, working connector already owns.

sync_mfcentral() requires a stored Bearer token (harvested from a mobile
WebView login — finos-kmp's MFCentralConnectScreen, PUT
/v1/connectors/mfcentral/token) and calls MFCentral's getportfolio endpoint
directly, no browser. If no token is on file (or it's rejected), returns an
error asking the user to reconnect via the app instead of attempting any
automation. Previously fell back to a full OTP + Playwright login when no
token was available — dropped 2026-08-06 after that fallback proved both
fragile (a cross-event-loop Redis bug that crashed every real run) and
unnecessary (the token path, once actually exercised live, round-tripped a
full portfolio with zero browser involvement — see CLAUDE.md).
"""

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_NAV_DATE_FMT = "%d-%b-%Y"


def _to_parsed_holdings(data: dict[str, Any]) -> list:
    from parsers.cams_cas_pdf import ParsedMFHolding

    holdings: list[ParsedMFHolding] = []
    for group in data.get("data", []):
        for scheme in group.get("schemes", []):
            if scheme.get("isDemat") == "Y":
                continue
            isin = scheme.get("isin")
            if not isin:
                continue

            nav_date_str = scheme.get("navDate") or ""
            try:
                nav_date = datetime.strptime(nav_date_str, _NAV_DATE_FMT).date()
            except ValueError:
                nav_date = date.today()

            rta = scheme.get("rtaName") or "CAMS"
            registrar = "KFINTECH" if rta == "KFIN" else rta

            units = scheme.get("availableUnits")
            if units is None:
                units = scheme.get("closingBalance") or 0

            holdings.append(ParsedMFHolding(
                folio_no=str(scheme.get("folio", "")),
                isin=isin,
                scheme_name=scheme.get("schemeName", ""),
                registrar=registrar,
                cost_value=Decimal(str(scheme.get("costValue") or 0)),
                units=Decimal(str(units)),
                nav_date=nav_date,
                nav=Decimal(str(scheme.get("nav") or 0)),
                market_value=Decimal(str(scheme.get("currentMktValue") or 0)),
            ))
    return holdings


async def sync_mfcentral(session: AsyncSession, person_id: UUID) -> dict:
    from api.repos import connector_settings as repo
    from api.services.mfcentral_token import fetch_via_token
    from sync.cams_sync import sync_cams_cas

    pan = await repo.get(session, person_id, "mfcentral", "pan")
    if not pan:
        return {"ok": False, "msg": "MFCentral credentials not configured"}

    token  = await repo.get(session, person_id, "mfcentral", "bearer_token")
    req_id = await repo.get(session, person_id, "mfcentral", "req_id")
    mobile = await repo.get(session, person_id, "mfcentral", "mobile")
    if not (token and req_id and mobile):
        return {"ok": False, "msg": "MFCentral not connected — reconnect via the app"}

    result = await fetch_via_token(pan, mobile, token, req_id)
    if not result["ok"]:
        if result.get("transient"):
            # Keep the stored token on transient network/upstream failures.
            logger.warning(
                "mfcentral_sync: person=%s transient fetch failure (%s) — keeping stored token",
                person_id, result["msg"],
            )
            return {"ok": False, "msg": f"MFCentral sync failed temporarily — try again later ({result['msg']})"}
        # Clear it rather than leave a dead token on file — its mere
        # presence is what /connectors/mfcentral reports as "connected" to
        # the app, so a stale one would silently lie about status.
        await repo.delete_keys(session, person_id, "mfcentral", ["bearer_token", "req_id", "mobile"])
        logger.info(
            "mfcentral_sync: person=%s stored token rejected (%s) — cleared, needs reconnect",
            person_id, result["msg"],
        )
        return {"ok": False, "msg": f"MFCentral token rejected — reconnect via the app ({result['msg']})"}

    logger.info("mfcentral_sync: person=%s used stored token", person_id)
    holdings = _to_parsed_holdings(result["data"])
    sync_result = await sync_cams_cas(
        session, person_id, holdings, as_of=date.today(), provider="mfcentral"
    )
    logger.info(
        "mfcentral_sync: person=%s created=%d updated=%d deactivated=%d",
        person_id, sync_result["created"], sync_result["updated"],
        sync_result.get("deactivated", 0),
    )
    return {"ok": True, **sync_result}
