"""
Per-user, per-bank candidate password generator for encrypted bank statement PDFs.

Banks protect statement PDFs with passwords derived from the card-holder's personal
details. Schemes differ per bank but all key off subsets of:
  - First N letters of name on card (sometimes uppercased, sometimes lowercased,
    spaces and periods stripped)
  - Date of birth in DDMM or DDMMYYYY format
  - Last 4 digits of the card/account number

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

    if not person_name:
        return results

    # Use name_on_card override if provided (card name can differ from profile name)
    effective_name = override.get("name_on_card") or person_name
    token = _name_token(effective_name, 4)
    if not token:
        return results

    bank_lower = bank.lower()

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
