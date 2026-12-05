"""
Recurring transaction detection.

normalize_merchant: shared description→merchant-key normalizer (Python, not SQL)
  — collapses embedded newlines first, then format-aware extraction.
  Used by both the /recurring endpoint and the /spend/breakdown?group_by=merchant endpoint.

detect_recurring: loads expense rows for a person, scores cadence+amount-stability,
  returns only real recurring hits with enriched metadata.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType

_EXCLUDED = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]


# ── Merchant-key normalization ────────────────────────────────────────────────

def normalize_merchant(description_raw: str) -> tuple[str, str] | None:
    """
    Return (kind, key) or None if no usable key can be extracted.

    kind ∈ {'MANDATE', 'UPI', 'CARD', 'OTHER'}
    key  is title-cased, ≥ 3 chars, suitable for grouping.

    Handles the two dominant formats in this dataset (both have embedded newlines):
      - 'WDL TFR\\nUPI/DR/<ref>/<PAYEE>/<BANK>/...'  (500/769 expense rows)
      - 'DEBIT ACHDr\\nNACH<num> <MERCHANT>'          (97/769 expense rows)
    """
    d = re.sub(r'\s+', ' ', description_raw).strip()

    # ── NACH / ACH / ECS / SI mandates — highest-confidence recurring signal ─
    # NACH is typically followed by digits (e.g. NACH00000000022924), so no \b after
    if re.search(r'(NACH\d*|ECS|\bMANDATE\b)', d, re.I) or re.search(r'\bACH[-\s]?D[RC]\b', d, re.I):
        key = None
        # 'DEBIT ACHDr NACH00000000022924 Groww'  → 'Groww'
        m = re.search(r'NACH\d+\s+(.+)', d, re.I)
        if m:
            key = m.group(1).strip()
        # 'ACH-DR-Groww-<ref>-UTIB7' / 'ACHDr HDFC Life 123456'  → merchant token
        if key is None:
            m = re.search(r'ACH[-\s]?D[RC][-\s]+([A-Za-z][\w&.\' -]*?)(?:[-\s]+[A-Z0-9]{6,}|$)', d, re.I)
            if m:
                key = m.group(1).strip()
        if key is None:
            m2 = re.search(r'ACH\S*\s+(.+)', d, re.I)
            key = (m2.group(1) if m2 else d).strip()
        key = _clean_key(key[:30])
        return ('MANDATE', key) if key else None

    # ── SI / standing-instruction prefix ─────────────────────────────────────
    if re.match(r'^SI\s+', d, re.I):
        key = _clean_key(d[3:25])
        return ('MANDATE', key) if key else None

    # ── WDL TFR UPI/DR/<ref>/<PAYEE>/<BANK>/... ─────────────────────────────
    m = re.match(r'(?:WDL TFR )?UPI/DR/\d+/(.+?)/[A-Z]{3,5}\d*/', d)
    if m:
        key = _clean_key(m.group(1))
        return ('UPI', key) if key else None

    # ── UPI/P2A or /P2M /<ref>/<name>/... , and IMPS/P2A/<ref>/<name>/... ────
    # Both forms carry the payee name as the token right after the numeric
    # ref, before any account-mask/bank-name suffix — capturing it directly
    # avoids the generic fallback below, whose ref/mask stripping is sensitive
    # to formatting drift (e.g. 'X613 388' vs 'X613388' — same payee, two
    # different fallback keys, fragmenting one payee's recurring series).
    m = re.match(r'(?:UPI|IMPS)/P2[AM]/\d+/(.+?)/', d)
    if m:
        key = _clean_key(m.group(1))
        return ('UPI', key) if key else None

    # ── UPI-<MERCHANT>-<vpa>@<psp>-... ──────────────────────────────────────
    m = re.match(r'UPI-(.+?)-\S+@', d)
    if m:
        key = _clean_key(m.group(1))
        return ('UPI', key) if key else None

    # ── Bare UPI-<PAYEE> — statement narration truncated before any VPA/bank
    # suffix (real example: "UPI-MANOJ KUMAR YADAV", nothing else). Without
    # this branch it falls to the generic fallback below, which keeps the
    # literal "UPI-" prefix baked into the key — harmless on its own, but the
    # same payee's SMS/email confirmations *do* carry the full
    # "UPI-<name>-<vpa>@<psp>" form and match the branch above instead,
    # producing a second, different key for the identical real-world payee.
    m = re.match(r"UPI-([A-Za-z][\w&.' -]*)$", d)
    if m:
        key = _clean_key(m.group(1)[:30])
        return ('UPI', key) if key else None

    # ── POS / ECOM card swipe ────────────────────────────────────────────────
    m = re.match(r'(?:POS|ECOM)\s+\d*\s*(.+)', d)
    if m:
        key = _clean_key(m.group(1)[:30])
        return ('CARD', key) if key else None

    # ── NEFT CR/DR-IFSC-PAYEE-... ───────────────────────────────────────────
    if re.match(r'NEFT (CR|DR)-', d):
        parts = d.split('-')
        key = _clean_key(parts[2]) if len(parts) > 2 else None
        return ('OTHER', key) if key else None

    # ── Fallback: strip ref numbers, take first 25 chars ────────────────────
    cleaned = re.sub(r'[0-9]{6,}|https?://\S+', '', d).strip()
    key = _clean_key(cleaned[:25])
    return ('OTHER', key) if key else None


def _clean_key(s: str) -> str | None:
    s = re.sub(r'[^A-Za-z0-9 .&\'-]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip().title()
    return s if len(s) >= 3 else None


# Email transaction rows carry the whole notification body in description_raw
# ("01-01-2026 Dear Rohan Verma, Here's the summary of your…"), so a date- or
# greeting-keyed fallback fragments every row into its own group. When the
# categorizer has already resolved a clean merchant we key on that instead.
_JUNK_LABEL = re.compile(r'^(?:\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|dear\b|txn\b|transaction\b)', re.I)

# A bare VPA handle ("q384401516@ybl") backfilled onto merchant_clean from a
# merged SMS/email confirmation isn't a human-meaningful merchant label — the
# same payee's other rows are usually keyed by name instead (statement rows,
# or a differently-formatted narration), so trusting the VPA here would split
# one real payee into a name-keyed series and a VPA-keyed series.
_VPA_LABEL = re.compile(r'^[\w.\-]+@[A-Za-z]+$')


def series_key(description_raw: str, merchant_clean: str | None = None) -> tuple[str, str, str] | None:
    """
    Return (kind, key, label) for grouping a transaction into a recurring series,
    or None if no usable merchant can be extracted.

    Prefers the already-resolved `merchant_clean` (fixes email rows whose
    description_raw is a full notification body); falls back to normalize_merchant.

    key   — canonical lowercase grouping key (stable across sources)
    label — title-cased display name
    kind  — MANDATE | UPI | CARD | OTHER (mandate signal always comes from the
            raw description, never from merchant_clean)
    """
    norm = normalize_merchant(description_raw)
    kind = norm[0] if norm else "OTHER"
    norm_label = norm[1] if norm and not _JUNK_LABEL.match(norm[1]) else None

    label: str | None = None
    if merchant_clean and _VPA_LABEL.match(merchant_clean.strip()):
        pass  # bare VPA handle — skip straight to norm_label below
    elif merchant_clean:
        mc = _clean_key(merchant_clean)
        # Reject merchant_clean that is itself junk (date/greeting leak).
        if mc and not _JUNK_LABEL.match(mc):
            # SMS carriers sometimes truncate the narration before FinOS ever
            # sees it (documented real examples: "SunitaRao"->"Meen",
            # "SWIGGY..."->"SWIG" — both <=5 chars). A short strict prefix of
            # the regex-derived label is that truncation, not a different
            # payee — prefer the fuller label so it doesn't fragment the
            # series key. Anything longer is trusted as-is (this is also the
            # deliberately-preferred path for email rows, whose
            # description_raw is a whole notification body).
            if norm_label and len(mc) <= 5 and norm_label.lower().startswith(mc.lower()):
                label = norm_label
            else:
                label = mc
    if label is None:
        label = norm_label

    if label is None:
        return None
    key = re.sub(r'\s+', ' ', label).strip().lower()
    return (kind, key, label)


# ── Periodicity scoring ───────────────────────────────────────────────────────

@dataclass
class RecurringResult:
    merchant: str        # display label
    merchant_key: str    # canonical lowercase grouping key
    kind: str
    cadence: str         # 'mandate' | 'monthly' | 'quarterly' | 'annual' | 'irregular'
    confidence: str      # 'high' | 'medium' | 'uncertain'
    typical_amount: float
    amount_varies: bool  # amount CV ≥ 0.25
    months_seen: int
    occurrences: int
    first_seen: date
    last_seen: date
    median_gap_days: int | None
    next_expected: date | None


def _cv(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = statistics.mean(values)
    return (statistics.pstdev(values) / mean) if mean else 0.0


def _classify(
    kind: str,
    median_gap: float | None,
    gap_cv: float,
    amount_cv: float,
    occurrences: int = 0,
    months: int = 0,
) -> tuple[str, str] | None:
    """
    Return (cadence, confidence) or None if not recurring.

    confidence ∈ {'high', 'medium', 'uncertain'}. The 'uncertain' tier is the
    new middle ground: the timing/amount looks periodic-ish but fails the strict
    gates — these get routed to LLM adjudication or human review rather than
    being silently dropped (which is what used to happen).
    """
    if kind == 'MANDATE':
        return ('mandate', 'high')
    if median_gap is None:
        return None

    # ── Confident bands ─────────────────────────────────────────────────────
    if 25 <= median_gap <= 35 and gap_cv < 0.4 and amount_cv < 0.25:
        return ('monthly', 'high')
    if 25 <= median_gap <= 35 and gap_cv < 0.5 and amount_cv < 0.4:
        return ('monthly', 'medium')
    if 85 <= median_gap <= 95 and amount_cv < 0.3:
        return ('quarterly', 'high' if gap_cv < 0.3 else 'medium')
    if 355 <= median_gap <= 375 and amount_cv < 0.3:
        return ('annual', 'high' if gap_cv < 0.3 else 'medium')

    # ── Uncertain tier: periodic-ish but outside the confident gates ─────────
    # (e.g. a variable-amount monthly bill, or a loosely-timed subscription).
    if 20 <= median_gap <= 45:
        return ('monthly', 'uncertain')
    if 70 <= median_gap <= 100:
        return ('quarterly', 'uncertain')
    if 330 <= median_gap <= 400:
        return ('annual', 'uncertain')
    # Repeats often across many months but with irregular cadence.
    if occurrences >= 4 and months >= 3:
        return ('irregular', 'uncertain')
    return None


# Minimum signal to even consider a group. Below this it cannot be told apart
# from a one-off; thinner groups never reach the LLM/review queue.
_MIN_OCCURRENCES = 2
_MIN_MONTHS = 2


async def detect_recurring(db: AsyncSession, person_id: UUID) -> list[RecurringResult]:
    """
    Detect recurring series for a person across THREE confidence tiers
    (high / medium / uncertain).

    Loads all outflows — not just spend-category ones — so SIP/insurance
    mandates (txn_type investment/transfer, normally excluded from spend) are
    surfaced as the highest-confidence recurring signal. Non-mandate excluded
    rows (plain transfers, CC payments) are still skipped. Spend analytics is
    untouched — this widening lives only in the recurring detector.
    """
    rows = await db.execute(
        select(
            Transaction.txn_date,
            Transaction.amount,
            Transaction.description_raw,
            Transaction.merchant_clean,
            Transaction.txn_type,
        )
        .where(Transaction.person_id == person_id)
        .where(Transaction.amount < 0)
        .where(Transaction.nature.is_(None))  # "not my money" flows aren't subscriptions
        .order_by(Transaction.txn_date)
    )
    all_rows = rows.all()

    # key -> (kind, label, [(date, amount), ...])
    groups: dict[str, tuple[str, str, list[tuple[date, float]]]] = {}
    for r in all_rows:
        sk = series_key(r.description_raw, r.merchant_clean)
        if sk is None:
            continue
        kind, key, label = sk
        # Excluded-type rows only count when they carry a mandate signal.
        if r.txn_type in _EXCLUDED and kind != 'MANDATE':
            continue
        if key not in groups:
            groups[key] = (kind, label, [])
        groups[key][2].append((r.txn_date, abs(float(r.amount))))

    results: list[RecurringResult] = []
    for key, (kind, label, entries) in groups.items():
        if len(entries) < _MIN_OCCURRENCES:
            continue
        months = {(d.year, d.month) for d, _ in entries}
        if len(months) < _MIN_MONTHS and kind != 'MANDATE':
            continue

        dates = sorted(d for d, _ in entries)
        amounts = [a for _, a in entries]
        gaps = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
        median_gap = statistics.median(gaps) if gaps else None
        gap_cv = _cv([float(g) for g in gaps]) if len(gaps) >= 2 else 0.0
        amount_cv = _cv(amounts)
        classification = _classify(kind, median_gap, gap_cv, amount_cv, len(entries), len(months))
        if classification is None:
            continue
        cadence, confidence = classification

        # 'high' needs enough history to rule out coincidence; 2-point matches
        # are demoted to 'medium' (a mandate signal stays high on its own merit).
        if confidence == 'high' and kind != 'MANDATE' and len(entries) < 3:
            confidence = 'medium'

        last_seen = max(dates)
        next_expected = (last_seen + timedelta(days=round(median_gap))) if median_gap else None

        results.append(RecurringResult(
            merchant=label,
            merchant_key=key,
            kind=kind,
            cadence=cadence,
            confidence=confidence,
            typical_amount=statistics.median(amounts),
            amount_varies=amount_cv >= 0.25,
            months_seen=len(months),
            occurrences=len(entries),
            first_seen=min(dates),
            last_seen=last_seen,
            median_gap_days=round(median_gap) if median_gap is not None else None,
            next_expected=next_expected,
        ))

    results.sort(key=lambda r: r.typical_amount, reverse=True)
    return results
