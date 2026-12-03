"""
Shared transaction-reference extractor.

Used by BOTH the SMS parser and the statement parsers so a UPI/NEFT/IMPS/ACH
reference extracted from an SMS can be matched (Tier 0) against the same
reference appearing in a bank/CC statement row.

Returns a `Reference(value, type, normalized)`:
  - value:      the reference exactly as it appeared (for display / audit)
  - type:       'upi_rrn' | 'neft_utr' | 'imps_ref' | 'ach_ref' | 'nach_umrn' | 'rd_ref'
  - normalized: uppercased, non-alphanumerics removed — the key used for matching

Design notes:
  - Strongest identifier wins (UPI RRN > NEFT UTR > IMPS > ACH > NACH > RD).
  - Leading zeros are NOT stripped: UPI RRNs are fixed 12-digit and UTRs are
    fixed-format; stripping zeros would risk collisions. We only uppercase and
    drop punctuation/whitespace. (Deliberate deviation from the design doc §C3.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Reference:
    value: str
    type: str
    normalized: str


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


# Ordered strongest-first. Each entry: (type, compiled_regex, group_index).
# Patterns are matched against a whitespace-normalized copy of the text.
_PATTERNS: list[tuple[str, re.Pattern, int]] = [
    # ── UPI RRN (12-digit) ────────────────────────────────────────────────────
    # Axis statement/SMS slash form:  UPI/P2M/515430746283/merchant
    ("upi_rrn", re.compile(r"UPI/P2[MAP]/(\d{12})\b", re.I), 1),
    # SBI statement:  UPI/DR/509112624204/payee  or  UPI/CR/546562541054/sender
    ("upi_rrn", re.compile(r"UPI/[DC]R/(\d{12})\b", re.I), 1),
    # IDBI / generic slash form:  UPI/627444349965/CRED
    ("upi_rrn", re.compile(r"\bUPI/(\d{12})(?:/|\b)", re.I), 1),
    # HDFC card SMS:  ... by UPI 514252630050 On ...
    ("upi_rrn", re.compile(r"\bby UPI\s+(\d{12})\b", re.I), 1),
    # HDFC email:  Your UPI transaction reference number is 514143470808
    #              UPI transaction reference no.: 615512559581
    #              UPI Transaction Reference Number: 725497411610 (variant B)
    ("upi_rrn", re.compile(r"UPI (?:transaction )?reference\s+(?:(?:number)\s*(is|:\s*)|(?:no\.?)\s*:?)\s*:?(\d{12})", re.I), 2),
    # Kotak:  UPI Ref 515430746283
    ("upi_rrn", re.compile(r"UPI[ :/]Ref(?:erence)?(?:\s*No\.?)?[: ]\s*(\d{12})", re.I), 1),
    # Kotak savings statement "Chq/Ref. No." column:  UPI-612499617287
    ("upi_rrn", re.compile(r"\bUPI-(\d{12})\b", re.I), 1),
    # HDFC combined-statement narration: UPI-<masked vpa/acct>-<IFSC>-<ref>-<narration>
    # e.g. "UPI-XXXXXXXXXX0051-HDFC0000001-030990022598-PAYMENT FROM PHONE" or
    # "UPI-DEEPAK MALHOTRA-9812340003@ptyes-CNRB0000033-302551164845-SENT USING..."
    # — the ref is always the hyphen-delimited segment that is *exactly* 12
    # digits, which may be 1-5 segments in (varies by how many name/VPA/IFSC
    # tokens precede it), so skip segments lazily until one matches \b\d{12}\b.
    ("upi_rrn", re.compile(r"\bUPI-(?:[^-\n]+-){1,5}?(\d{12})\b", re.I), 1),

    # ── IMPS ──────────────────────────────────────────────────────────────────
    ("imps_ref", re.compile(r"IMPS[/ :](?:P2[MAP]/)?(\d{9,14})\b", re.I), 1),
    # IMPS statement narration with the ref in a trailing parenthetical:
    # "IMPS TO ID: SUNITARAO (615118625493)" — found in prod 2026-07-11 as a
    # real duplicate: this shape's ref wasn't extracted at all, so Tier-0
    # dedup never even tried a lookup against the ref-bearing copy of the
    # same transaction (e.g. "IMPS/P2A/615118625493/SunitaRao/...").
    ("imps_ref", re.compile(r"IMPS TO ID:.*?\((\d{9,14})\)", re.I), 1),

    # ── NACH mandate (UMRN) ───────────────────────────────────────────────────
    # MUST be before the NEFT catch-alls: NACH\d+ (e.g. NACH00000000022924)
    # matches both [A-Z]{4}[A-Z]?N?\d{12,20} and [A-Z]{4,6}\d{10,18} and
    # would be misclassified as a per-transaction NEFT UTR.  NACH UMRNs are
    # mandate IDs that repeat on every monthly debit — exclude from dedup.
    ("nach_umrn", re.compile(r"\b(NACH\d{10,20})\b", re.I), 1),
    ("nach_umrn", re.compile(r"UMRN\s+([A-Z0-9]+)", re.I), 1),

    # ── NEFT / UTR ────────────────────────────────────────────────────────────
    # Slash form:  NEFT/MB/AXOMB40002200544/...
    ("neft_utr", re.compile(r"NEFT[/ ](?:[A-Z]{2,4}/)?([A-Z]{3,5}[A-Z0-9]{8,20})\b", re.I), 1),
    # Long UTR token: UTIBN62025052831267474, HDFCN...  (4-5 letters + 12-20 digits)
    ("neft_utr", re.compile(r"\b([A-Z]{4}[A-Z]?N?\d{12,20})\b"), 1),
    # Trailing bank ref in HDFC savings NEFT:  ...-AXOMB33202006540 / HDFCH00329453006
    # 4-6 uppercase letters + 10-18 digits. The 10-digit floor excludes IFSC codes
    # (e.g. UTIB0000131 has only 7 trailing digits) and account numbers.
    ("neft_utr", re.compile(r"\b([A-Z]{4,6}\d{10,18})\b"), 1),

    # ── ACH (auto-debits: Groww SIP, MaxLife, mandates) ──────────────────────
    # ACH-DR-Groww-0000JT4J5WAAS8AIYI260901320352-UTIB7
    ("ach_ref", re.compile(r"ACH[-/](?:DR|CR)[-/][^-/\s]+[-/]([A-Z0-9]{10,})", re.I), 1),

    # ── Recurring deposit ─────────────────────────────────────────────────────
    ("rd_ref", re.compile(r"\bRD/(\d{8,})\b", re.I), 1),

    # ── Internal Fund Transfer (Axis dividend/interest credit emails) ────────
    # "...has been initiated with transaction reference no. IFT26187006103."
    ("ift_ref", re.compile(r"\btransaction reference no\.?\s+(IFT\w+)\b", re.I), 1),
]


def extract_reference(text: str | None) -> Reference | None:
    """
    Extract the strongest transaction reference from SMS body or statement
    description text. Returns None if none found.
    """
    if not text:
        return None
    t = " ".join(text.split())  # collapse whitespace (SMS are often multi-line)
    for ref_type, pat, gi in _PATTERNS:
        m = pat.search(t)
        if m:
            raw = m.group(gi).strip()
            if raw:
                return Reference(value=raw, type=ref_type, normalized=_norm(raw))
    return None


# Reference types that repeat across months for the same mandate/account and so
# must NEVER be used as a dedup key (they'd falsely merge separate installments):
#   nach_umrn — NACH mandate UMRN, identical on every monthly auto-debit
#   rd_ref    — the RD account number, identical on every monthly RD deposit
_NON_UNIQUE_REF_TYPES = {"nach_umrn", "rd_ref"}


def extract_reference_value(text: str | None) -> str | None:
    """
    Return the normalized reference for transaction dedup, or None.

    Repeating mandate/account identifiers (see _NON_UNIQUE_REF_TYPES) are
    excluded: they recur on every monthly debit and would cause Tier-0 to falsely
    merge different months into one transaction.  Use extract_reference()
    directly if you need the type.
    """
    ref = extract_reference(text)
    if ref is None or ref.type in _NON_UNIQUE_REF_TYPES:
        return None
    return ref.normalized
