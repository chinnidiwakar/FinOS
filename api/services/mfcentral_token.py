"""
MFCentral sync via a mobile-harvested Bearer token — no browser automation.

Formerly api/services/mfcentral_playwright.py, which also drove a headless
Playwright login (OTP + reCAPTCHA) as a fallback when no token was on file.
Dropped 2026-08-06: that fallback crashed daily with a cross-event-loop Redis
bug (fixed once, then removed rather than kept as unproven fallback code) —
see CLAUDE.md. The token path below is the one actually verified working
live: a real, freshly re-harvested token round-tripped a full portfolio via
fetch_via_token() with zero browser involvement. sync_mfcentral() now simply
errors asking the user to reconnect via the mobile WebView (finos-kmp's
MFCentralConnectScreen) when no valid token is on file, instead of falling
back to automation.

Two earlier dead ends before landing on the getportfolio JSON endpoint below,
both confirmed against real downloaded files rather than assumed:
  - The instant "Summary" CAS PDF has no ISIN column and a row shape
    parsers/cams_cas_pdf.py doesn't recognize — parsed to 0 holdings.
  - The "Detailed" CAS PDF (the shape the parser actually expects) is
    generated asynchronously ("~30-60 min after request") and turned out to
    be a per-transaction ledger, not a one-row-per-fund summary, with
    observed text corruption on column overlap during PDF extraction.

The actual answer: MFCentral's own Portfolio/Statement page is a SPA that
loads its data from POST https://services.mfcentral.com/user/getportfolio —
plain JSON, ISIN included per scheme, no PDF anywhere. sync/mfcentral_sync.py
turns it into the same ParsedMFHolding shape parsers/cams_cas_pdf.py already
produces, so sync/cams_sync.py::sync_cams_cas needs no changes.

MFCentral's own session isn't cookie-based at all — confirmed live by
inspecting a real authenticated request: it's a Bearer JWT (no `exp` claim;
the site enforces expiry server-side — observed ~24h from a real "session
timeout" prompt) stored in `localStorage['persist:mf-central']`
(Redux-persist, JSON-in-JSON: `JSON.parse(JSON.parse(raw).authReducer)
.token`), sent as `Authorization: Bearer <token>` with no Cookie header. The
getportfolio POST body also needs a `reqId` from that same blob. finos-kmp's
MFCentralConnectScreen WebView harvests this on login and PUTs it to
/v1/connectors/mfcentral/token.
"""


async def fetch_via_token(pan: str, mobile: str, token: str, req_id: str) -> dict:
    """Direct HTTP call using a harvested Bearer token. Returns
    {"ok": True, "data": dict} on success, {"ok": False, "msg": str} if the
    token's expired/invalid/rejected (caller should ask the user to
    reconnect via the mobile WebView).

    Confirmed live: a bare Authorization header gets a 401 even for a
    still-valid token — some anti-bot/fingerprint check server-side rejects
    a non-browser-shaped request regardless of token validity. Sending the
    same User-Agent/Origin/Referer/sec-ch-ua* a real browser sends (values
    captured from an actual authenticated session) is what actually made
    the difference between 401 and 200 in that test, not the token itself.
    """
    import httpx

    body = {
        "email": "",
        "mobile": mobile,
        "pan": pan,
        "pekrn": "",
        "reqId": req_id,
        "metaData": {"appType": "WEB", "OSVersion": "", "deviceName": "", "deviceOS": "FinOS"},
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
        ),
        "Origin": "https://app.mfcentral.com",
        "Referer": "https://app.mfcentral.com/",
        "sec-ch-ua": '"Not;A=Brand";v="8", "Chromium";v="150", "Google Chrome";v="150"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
    }
    _GETPORTFOLIO_URL = "https://services.mfcentral.com/user/getportfolio"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(_GETPORTFOLIO_URL, json=body, headers=headers)
        if r.status_code != 200:
            # Only an explicit auth rejection should make callers discard the
            # stored token. Rate limits / 5xx / odd upstream responses are
            # retryable and must not disconnect the user.
            transient = r.status_code != 401 and r.status_code != 403
            return {
                "ok": False,
                "transient": transient,
                "msg": f"Stored token rejected — HTTP {r.status_code}",
            }
        data = r.json()
        if not isinstance(data, dict) or "data" not in data or not isinstance(data.get("data"), list):
            return {
                "ok": False,
                "transient": True,
                "msg": "MFCentral returned an unexpected portfolio response",
            }
        # An empty list is a valid portfolio (e.g. no non-demat MF holdings).
        return {"ok": True, "data": data}
    except Exception as e:
        return {"ok": False, "transient": True, "msg": f"Direct token fetch failed: {e}"}
