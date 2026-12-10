"""
Parser-gap detector: classify failed email/SMS ingest rows to surface actionable
parser gaps in the "Needs attention" activity card.

analyze_gaps() takes raw UnsupportedSender rows (already grouped by sender from
the /activity/unsupported query) and annotates each with:
  - parser_candidate: True when the sender has enough transaction-signal failures
    to justify writing a new parser (or fixing an existing one)
  - classification: "unrouted" | "parser_drift" | "noise"
  - txn_signal: human-readable description of detected signals (amount, direction,
    account tail)

Classification rules:
  noise        — no transaction signal in subject or sample body → not actionable
  unrouted     — bank not recognised by _bank_from_sender → new parser needed
  parser_drift — bank recognised but parse_email() returns None for sample →
                 existing parser no longer matches (format changed / new alert type)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from parsers.email_parser import _bank_from_sender, parse_email

# Minimum failure count before we surface a sender as a parser candidate.
_MIN_COUNT = 3

_AMT_PAT   = re.compile(r"(?:\b(?:INR|Rs\.?|USD)|₹)\s*[\d,]+(?:\.\d+)?", re.I)
_DIR_PAT   = re.compile(r"\b(debited|credited|spent|payment|debit|credit)\b", re.I)
_ACCT_PAT  = re.compile(r"\bXX\d{4}\b|ending\s+\d{4}|A/c\s+no\.\s+XX\d{4}", re.I)
_BAL_ONLY_PAT = re.compile(r"\b(?:available\s+balance\s+in|available\s+bal\s+in)\b", re.I)


def _txn_signals(subject: str, body: str) -> list[str]:
    """Return detected transaction signal descriptions (non-empty = financial alert)."""
    text = f"{subject} {body}"
    signals = []
    m = _AMT_PAT.search(text)
    if m:
        signals.append(m.group(0).strip())
    if _DIR_PAT.search(text):
        m2 = _DIR_PAT.search(text)
        signals.append(m2.group(1).lower())  # type: ignore[union-attr]
    if _ACCT_PAT.search(text):
        signals.append("account-tail")
    return signals


@dataclass
class GapAnnotation:
    parser_candidate: bool
    classification: str   # "unrouted" | "parser_drift" | "noise"
    txn_signal: str | None


def annotate(
    channel: str,
    sender: str,
    count: int,
    sample_subject: str | None,
    sample_raw_body: str | None,
) -> GapAnnotation:
    """
    Return a GapAnnotation for one (channel, sender) group.
    Called per-row after the DB query.
    """
    subj = sample_subject or ""
    body = sample_raw_body or ""

    signals = _txn_signals(subj, body)
    has_signal = bool(signals)
    signal_str = ", ".join(signals) if signals else None

    if not has_signal or count < _MIN_COUNT:
        return GapAnnotation(
            parser_candidate=False,
            classification="noise",
            txn_signal=signal_str,
        )

    # Balance-only snapshots ("Available balance in your account ending XX6816..."
    # / "Available Bal in HDFC Bank A/c XX6816...") have no transaction direction
    # and are not debit/credit alerts.
    text = f"{subj} {body}"
    if _BAL_ONLY_PAT.search(text) and not _DIR_PAT.search(text):
        return GapAnnotation(
            parser_candidate=False,
            classification="noise",
            txn_signal=signal_str,
        )

    # Statement-delivery addresses (e.g. estatement@yes.bank.in) carry PDF
    # attachments, not transaction-alert bodies — parse_email() is never meant
    # to parse them, so flagging them as "Format changed" is a false positive.
    if channel == "email" and any(k in sender.lower() for k in ("estatement@", "emailstatement@", "statements@")):
        return GapAnnotation(
            parser_candidate=False,
            classification="noise",
            txn_signal=signal_str,
        )

    if channel != "email":
        # SMS gaps: for now just mark unrouted; SMS has its own parser
        return GapAnnotation(
            parser_candidate=True,
            classification="unrouted",
            txn_signal=signal_str,
        )

    bank = _bank_from_sender(sender)
    if bank is None:
        return GapAnnotation(
            parser_candidate=True,
            classification="unrouted",
            txn_signal=signal_str,
        )

    # Bank is recognised — check if the sample parses
    import datetime as _dt
    _now = _dt.datetime.utcnow()
    result = parse_email(body or subj, sender, subj, _now)
    if result is None:
        return GapAnnotation(
            parser_candidate=True,
            classification="parser_drift",
            txn_signal=signal_str,
        )

    # Parses fine — must have been a transient failure or already fixed
    return GapAnnotation(
        parser_candidate=False,
        classification="noise",
        txn_signal=signal_str,
    )
