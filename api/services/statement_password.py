"""
Per-user, per-bank candidate password generator for encrypted bank statement PDFs.

Banks protect statement PDFs with passwords derived from the card-holder's personal
details. Schemes differ per bank but all key off subsets of:
  - First N letters of name on card (sometimes uppercased, sometimes lowercased,
    spaces and periods stripped)
  - Date of birth in DDMM or DDMMYYYY format
  - Last 4 digits of the card/account number
  - A non-derivable identifier: IDBI Bank e-statements use the 8-digit Customer
    ID (CIF). That can't be computed from profile data — callers pass it as
    `extras` (harvested from the email text or holding metadata) or via the
    per-holding password override, and both rank ahead of derived guesses.

This module returns an ORDERED list of candidate passwords to try. The ingest
layer tries each in order and uses whichever opens the PDF — so adding both cases
(upper/lower) is cheap and makes derivation robust to bank-side variations.

Per-user correctness: all inputs (name, dob, last4, override) come from the vault
(api/repos/statement_secrets) and the holding metadata for THAT user. Nothing here
is hardcoded to any individual.
"""

from __future__ import annotations

import re
from datetime import date


def _name_token(name: str, n: int = 4) -> str:
    """Strip spaces, periods, salutations; return first n alpha chars."""
    cleaned = re.sub(r"[^a-zA-Z]", "", name)
    return cleaned[:n]


def _ddmm(dob: date) -> str:
    return f"{dob.day:02d}{dob.month:02d}"


def _ddmmyyyy(dob: date) -> str:
    return f"{dob.day:02d}{dob.month:02d}{dob.year}"


def candidate_passwords(
    bank: str,
    person_name: str,
    dob: date | None,
    last4: str | None,
    override: dict | None = None,
    extras: list[str] | None = None,
) -> list[str]:
    """
    Return an ordered, deduplicated list of candidate passwords for the given bank.

    Args:
        bank        : "icici" | "axis" | "hdfc" | ... (case-insensitive)
        person_name : name from profile OR override["name_on_card"] (use whichever
                      the caller selects before calling here)
        dob         : date of birth from statement_secrets; None if not set
        last4       : card/account last-4 from holding metadata; None if not available
        override    : dict from get_override() — may contain "password", "name_on_card"
        extras      : extra password hints that aren't derivable from profile data
                      (e.g. an IDBI Customer ID harvested from the email body or
                      stored on the holding). Tried right after an explicit override.

    Returns:
        List of passwords to try in order. First match wins. Empty list means we
        have insufficient data to derive (will surface as "skipped" in activity log).
    """
    override = override or {}
    seen: set[str] = set()
    results: list[str] = []

    def add(*candidates: str) -> None:
        for c in candidates:
            c = c.strip()
            if c and c not in seen:
                seen.add(c)
                results.append(c)

    # Explicit override tried first — universal escape hatch
    if override.get("password"):
        add(override["password"])

    # Extra hints (Customer ID harvested from the email/holding metadata) rank
    # above derived guesses: they're the most likely actual unlock password.
    for extra in extras or []:
        if extra:
            add(str(extra))

    # Banks whose scheme never uses the cardholder name can proceed without it
    # (e.g. SBI Card = DOB + last4; YES = DOB alone). Everyone else needs a
    # name token below.
    bank_lower = bank.lower()
    name_optional = "sbi" in bank_lower or "yes" in bank_lower

    if not person_name and not name_optional:
        return results

    # Use name_on_card override if provided (card name can differ from profile name)
    effective_name = override.get("name_on_card") or person_name
    token = _name_token(effective_name, 4) if effective_name else ""
    if not token and not name_optional:
        return results

    if "icici" in bank_lower:
        # ICICI: lowercase token + DDMM  (e.g. "arun" + "1806" → "arun1806")
        if dob:
            add(
                token.lower() + _ddmm(dob),
                token.upper() + _ddmm(dob),
                token.lower() + _ddmmyyyy(dob),
                token.upper() + _ddmmyyyy(dob),
            )
        if last4:
            add(token.lower() + last4, token.upper() + last4)

    elif "axis" in bank_lower:
        # Axis option 1: UPPER token + DDMM  (e.g. "ARUN1806")
        # Axis option 2: UPPER token + last4 (e.g. "ARUN1234")
        if dob:
            add(
                token.upper() + _ddmm(dob),
                token.lower() + _ddmm(dob),
                token.upper() + _ddmmyyyy(dob),
                token.lower() + _ddmmyyyy(dob),
            )
        if last4:
            add(token.upper() + last4, token.lower() + last4)

    elif "kotak" in bank_lower:
        # Kotak savings statement: lowercase token + DDMM (same shape as ICICI,
        # confirmed against a real statement)
        if dob:
            add(
                token.lower() + _ddmm(dob),
                token.upper() + _ddmm(dob),
                token.lower() + _ddmmyyyy(dob),
                token.upper() + _ddmmyyyy(dob),
            )
        if last4:
            add(token.lower() + last4, token.upper() + last4)

    elif "hdfc" in bank_lower:
        # HDFC: UPPER token + DDMM  (confirmed from sample)
        if dob:
            add(
                token.upper() + _ddmm(dob),
                token.lower() + _ddmm(dob),
                token.upper() + _ddmmyyyy(dob),
                token.lower() + _ddmmyyyy(dob),
            )
        if last4:
            add(token.upper() + last4, token.lower() + last4)

    elif "idbi" in bank_lower:
        # IDBI Bank e-statements are locked with the 8-digit Customer ID (CIF),
        # which is not derivable from profile data — it arrives via the explicit
        # override or `extras` (harvested from the email text / holding
        # metadata), both already added above. Keep the generic name+DOB/last4
        # combinations afterwards so an unusual IDBI statement still degrades
        # gracefully instead of failing outright.
        if dob:
            add(
                token.upper() + _ddmm(dob),
                token.lower() + _ddmm(dob),
                token.upper() + _ddmmyyyy(dob),
                token.lower() + _ddmmyyyy(dob),
            )
        if last4:
            add(token.upper() + last4, token.lower() + last4)

    elif "sbi" in bank_lower:
        # SBI Card (PULSE / Cashback / …): DDMMYYYY + last4, confirmed by the
        # cardholder. Last-4 comes from the holding metadata (the statement only
        # masks to two digits). Every combination is guarded — last4 or dob may
        # be None — and cheap alternates are appended so a card-vs-account quad
        # mismatch degrades instead of failing outright.
        if dob and last4:
            add(
                _ddmmyyyy(dob) + last4,
                _ddmm(dob) + last4,
                last4 + _ddmmyyyy(dob),
            )
        if dob:
            add(_ddmmyyyy(dob), _ddmm(dob))
        if last4:
            add(last4)

    elif "yes" in bank_lower:
        # YES BANK Credit Card (Uni / Uni RuPay): Date of Birth in DDMMYYYY format
        if dob:
            add(_ddmmyyyy(dob), _ddmm(dob))
            if token:
                add(token.upper() + _ddmm(dob), token.lower() + _ddmm(dob))

    else:
        # Unknown bank — try all common combos so new banks degrade gracefully
        if dob:
            add(
                token.upper() + _ddmm(dob),
                token.lower() + _ddmm(dob),
                token.upper() + _ddmmyyyy(dob),
                token.lower() + _ddmmyyyy(dob),
            )
        if last4:
            add(token.upper() + last4, token.lower() + last4)

    return results


# ── Non-derivable identifier hints (IDBI Customer ID) ────────────────────────

# Anchored label → numeric identifier patterns for identifiers printed in email
# bodies/subjects ("Customer ID: 82744058", "Cust. ID - …", "CIF No. …").
# IDBI e-statements are locked with the 8-digit Customer ID (CIF), so harvesting
# it from the email is the only way to unlock without the user re-typing it.
_CUSTOMER_ID_PATTERNS: tuple[re.Pattern, ...] = (
    re.compile(
        r"\bcustomer\s*(?:id|identification(?:\s*(?:no|number))?|no|number|code)\b"
        r"\.?\s*(?:is\s*)?(?:[:=#\-–]\s*)?(\d{6,14})\b",
        re.I,
    ),
    re.compile(r"\bcust\.?\s*id\b\.?\s*(?:is\s*)?(?:[:=#\-–]\s*)?(\d{6,14})\b", re.I),
    re.compile(r"\b(?:cif|crn)\s*(?:no|number|id)?\b\.?\s*(?:is\s*)?(?:[:=#\-–]\s*)?(\d{6,14})\b", re.I),
    re.compile(r"\b(?:user|client)\s*id\b\.?\s*(?:is\s*)?(?:[:=#\-–]\s*)?(\d{6,14})\b", re.I),
)


def extract_customer_id_hints(*texts: str | None) -> list[str]:
    """
    Pull customer-id-like numbers out of email text (labels like "Customer ID",
    "Cust ID", "CIF", "CRN", "User ID", "Client ID"). Ordered, deduplicated.
    """
    out: list[str] = []
    seen: set[str] = set()
    for text in texts:
        if not text:
            continue
        for pat in _CUSTOMER_ID_PATTERNS:
            for m in pat.finditer(text):
                val = m.group(1)
                if val not in seen:
                    seen.add(val)
                    out.append(val)
    return out


def holding_password_extras(bank: str, metadata: dict | None) -> list[str]:
    """
    Password hints stored on the holding itself.

    - explicit identifiers: customer_id / customer_number / cif / cif_number
    - IDBI accounts: the full account number and its zero-stripped form (cheap
      fallbacks in case the statement uses the account number rather than CIF;
      wrong guesses cost one failed PDF open)
    """
    meta = metadata or {}
    hints: list[str] = []
    for key in ("customer_id", "customerId", "customer_number", "cif", "cif_number"):
        val = str(meta.get(key) or "").strip()
        if val:
            hints.append(val)

    if "idbi" in bank.lower():
        digits = "".join(ch for ch in str(meta.get("account_number") or "") if ch.isdigit())
        if digits:
            hints.append(digits)
            stripped = digits.lstrip("0")
            if stripped:
                hints.append(stripped)

    out: list[str] = []
    seen: set[str] = set()
    for h in hints:
        h = h.strip()
        if h and h not in seen:
            seen.add(h)
            out.append(h)
    return out
