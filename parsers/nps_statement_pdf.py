"""
Protean (NSDL CRA) NPS Transaction Statement PDF parser.

Extracts PRAN, Tier (I / II), statement period end date, total contribution,
total holdings value, XIRR, and per-scheme holdings (scheme name, allocation %,
value, units, NAV).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber


@dataclass(frozen=True)
class ParsedNPSScheme:
    scheme_name: str
    asset_class: str | None     # "E" | "C" | "G" | "A"
    allocation_pct: Decimal | None
    units: Decimal
    nav: Decimal
    value: Decimal


@dataclass(frozen=True)
class ParsedNPSStatement:
    pran: str
    tier: str                   # "Tier I" | "Tier II"
    as_of_date: date
    total_value: Decimal
    total_contribution: Decimal
    xirr: float | None
    schemes: list[ParsedNPSScheme]


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").strip())


def _asset_class_from_name(name: str) -> str | None:
    m = re.search(r"\bSCHEME\s+([ECGA])\b", name, re.I)
    return m.group(1).upper() if m else None


def parse_protean_nps_pdf(
    file_path: Path | str, password: str | None = None
) -> ParsedNPSStatement | None:
    """Parse a Protean (NSDL CRA) NPS statement PDF. Returns None if not recognized."""
    path = Path(file_path)
    try:
        with pdfplumber.open(path, password=password or "") as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        return None

    if "NPS TRANSACTION STATEMENT" not in text or "PRAN" not in text:
        return None

    pran_m = re.search(r"\bPRAN\s+(\d{12})\b", text)
    if not pran_m:
        return None
    pran = pran_m.group(1)

    tier_m = re.search(r"Tier\s+(II|I)\s+Account", text, re.I)
    tier = f"Tier {tier_m.group(1).upper()}" if tier_m else "Tier I"

    # Period: "Oct 01, 2026 To Oct 31, 2026"
    period_m = re.search(
        r"[A-Za-z]{3}\s+\d{1,2},\s+\d{4}\s+To\s+([A-Za-z]{3}\s+\d{1,2},\s+\d{4})",
        text,
    )
    if period_m:
        try:
            as_of_date = datetime.strptime(period_m.group(1).strip(), "%b %d, %Y").date()
        except ValueError:
            as_of_date = date.today()
    else:
        as_of_date = date.today()

    # Allocation percentages: "Scheme 1 NPS TRUST ... 75.00%" (name may wrap across lines)
    alloc_by_name: dict[str, Decimal] = {}
    for m in re.finditer(
        r"Scheme\s+\d+\s+(NPS\s+TRUST[\s\S]+?)\s+(\d{1,3}(?:\.\d+)?)%\s*(?:\n\s*([A-Z]+))?",
        text,
    ):
        raw_name = m.group(1)
        tail = m.group(3) or ""
        full_name = " ".join(f"{raw_name} {tail}".split())
        try:
            alloc_by_name[full_name.upper()] = _dec(m.group(2))
        except InvalidOperation:
            pass

    # Investment Summary: "(A) (B) (C) D=(A-B)+C (E)\n1,26,008.56 2 1,00,000.00 ..."
    # Allow minor spacing/newline variations between header labels and numeric row.
    total_value = Decimal(0)
    total_contribution = Decimal(0)
    sum_m = re.search(
        r"\(A\)\s+\(B\)\s+\(C\)\s+D\s*=\s*\(\s*A\s*-\s*B\s*\)\s*\+\s*C\s+\(E\)\s+"
        r"([\d,]+\.\d+)\s+[\d,]+\s+([\d,]+\.\d+)",
        text,
        re.I,
    )
    if sum_m:
        total_value = _dec(sum_m.group(1))
        total_contribution = _dec(sum_m.group(2))
    else:
        # Fallback: look for "Investment Summary" block with 2+ currency figures
        inv_block = re.search(r"Investment\s+Summary(.*?)Investment\s+Details", text, re.S | re.I)
        if inv_block:
            nums = re.findall(r"([\d,]+\.\d{2})", inv_block.group(1))
            if len(nums) >= 2:
                try:
                    total_value = _dec(nums[0])
                    total_contribution = _dec(nums[1])
                except InvalidOperation:
                    pass

    xirr: float | None = None
    xirr_m = re.search(r"Return on Investment\s+(-?\d+(?:\.\d+)?)%", text, re.I)
    if not xirr_m:
        xirr_m = re.search(r"\(XIRR\)[^\d\n-]{0,30}(-?\d+(?:\.\d+)?)%", text, re.I)
    if xirr_m:
        try:
            xirr = float(xirr_m.group(1))
        except ValueError:
            xirr = None

    # Scheme Wise Summary block:
    # "Investment Details - Scheme Wise Summary" ... until "Changes made during"
    sec_m = re.search(
        r"Investment Details\s*-\s*Scheme Wise Summary(.*?)(?:Changes made during|Contribution/Redemption Details|Transaction Details|$)",
        text,
        re.S,
    )
    schemes: list[ParsedNPSScheme] = []
    if sec_m:
        sec_text = sec_m.group(1)
        # Lines like:
        # "NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME 95,012.47 1,848.5924 51.3972"
        # "E - TIER I DIRECT"
        lines = [ln.strip() for ln in sec_text.splitlines() if ln.strip()]
        i = 0
        while i < len(lines):
            ln = lines[i]
            row_m = re.match(
                r"^(NPS\s+TRUST.+?)\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)$",
                ln,
                re.I,
            )
            if row_m:
                name_parts = [row_m.group(1).strip()]
                val = _dec(row_m.group(2))
                units = _dec(row_m.group(3))
                nav = _dec(row_m.group(4))
                # Consume wrapped continuation lines that don't start a new row
                j = i + 1
                while j < len(lines) and not lines[j].upper().startswith("NPS TRUST"):
                    name_parts.append(lines[j])
                    j += 1
                scheme_name = " ".join(" ".join(name_parts).split())
                alloc = alloc_by_name.get(scheme_name.upper())
                if alloc is None:
                    # Fallback fuzzy match against alloc_by_name keys
                    for k, v in alloc_by_name.items():
                        if k in scheme_name.upper() or scheme_name.upper() in k:
                            alloc = v
                            break
                schemes.append(ParsedNPSScheme(
                    scheme_name=scheme_name,
                    asset_class=_asset_class_from_name(scheme_name),
                    allocation_pct=alloc,
                    units=units,
                    nav=nav,
                    value=val,
                ))
                i = j
            else:
                i += 1

    if not schemes:
        return None

    if total_value == 0:
        total_value = sum((s.value for s in schemes), Decimal(0))

    return ParsedNPSStatement(
        pran=pran,
        tier=tier,
        as_of_date=as_of_date,
        total_value=total_value,
        total_contribution=total_contribution,
        xirr=xirr,
        schemes=schemes,
    )
