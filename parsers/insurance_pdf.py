"""
Health insurance policy PDF parser (initial support: HDFC ERGO Optima Restore
and similar Indian policy schedule PDFs using pdfplumber).

Extracts core policy metadata, insured members, nominee details, premium
breakdown, and key health benefits/waiting periods from the PDF text so the
Insurance Vault can auto-fill new policies and verify uploaded documents.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber


@dataclass
class ParsedPolicyMember:
    person_name: str
    relationship: str = "self"
    member_id: str | None = None
    date_of_birth: str | None = None
    individual_sum_insured: str | None = None


@dataclass
class ParsedInsurancePolicy:
    provider: str | None = None
    policy_name: str | None = None
    policy_number: str | None = None
    policy_category: str = "health"
    policy_type: str | None = None
    policy_owner: str | None = None
    commencement_date: str | None = None
    issuance_date: str | None = None
    period_start: str | None = None
    expiry_date: str | None = None
    next_premium_date: str | None = None
    sum_assured: str | None = None
    multiplier_benefit: str | None = None
    total_sum_insured: str | None = None
    premium_amount: str | None = None
    net_premium: str | None = None
    discount_amount: str | None = None
    premium_frequency: str = "yearly"
    deductible: str | None = None
    copay_percent: str | None = None
    restoration_benefit: str | None = None
    ped_waiting_months: int | None = None
    nominee_name: str | None = None
    nominee_relationship: str | None = None
    members: list[ParsedPolicyMember] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _clean_num(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip()
    try:
        val = Decimal(cleaned)
        return str(val.quantize(Decimal("0.01"))) if "." in cleaned else str(int(val))
    except (InvalidOperation, ValueError):
        return None


def _parse_dmy(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    for fmt in ("%d/%m/%Y", "%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _title_name(raw: str | None) -> str | None:
    if not raw:
        return None
    s = re.sub(r"^(?:mr|mrs|ms|dr|shri|smt)\.?\s+", "", raw.strip(), flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" ,:-")
    return s.title() if s else None


def _parse_hdfc_ergo(pages_text: list[str]) -> ParsedInsurancePolicy:
    full = "\n".join(pages_text)
    p = ParsedInsurancePolicy(provider="HDFC ERGO", policy_category="health", premium_frequency="yearly")

    # Policy name from renewal header or schedule title
    m = re.search(r"Renewal of Your\s*\(\s*([^)]+?)\s*\)\s*Insurance Policy", full, re.I)
    if not m:
        m = re.search(r"Policy Schedule\s*-\s*\(\s*([^)]+?)\s*\)", full, re.I)
    if m:
        p.policy_name = re.sub(r"\s+", " ", m.group(1)).strip()
        lower = p.policy_name.lower()
        if "floater" in lower:
            p.policy_type = "family_floater"
        elif "individual" in lower:
            p.policy_type = "individual_health"
        elif "senior" in lower:
            p.policy_type = "senior_citizen"
        elif "super top" in lower:
            p.policy_type = "super_top_up"
        elif "top" in lower:
            p.policy_type = "top_up"
        else:
            p.policy_type = "individual_health"

    # Policy number (strip spaces)
    m = re.search(r"Policy\s+(?:No|Number)\s*:?\s*([\d\s]{12,28})", full, re.I)
    if m:
        digits = re.sub(r"\s+", "", m.group(1))
        if len(digits) >= 10:
            p.policy_number = digits

    # Owner / Policy Holder
    m = re.search(r"Policy\s+Holder[’']?s\s+Name\s+([^\r\n]+)", full, re.I)
    if not m:
        m = re.search(r"Dear\s+((?:Mr|Mrs|Ms|Dr)?\.?\s*[A-Za-z][A-Za-z\s.]{2,60}?)\s*,", full, re.I)
    if m:
        p.policy_owner = _title_name(m.group(1))

    # Dates
    m = re.search(r"First\s+policy\s+inception\s+date\s+(\d{2}/\d{2}/\d{4})", full, re.I)
    if m:
        p.commencement_date = _parse_dmy(m.group(1))

    m = re.search(r"Policy\s+Issuance\s+Date\s+(\d{2}/\d{2}/\d{4})", full, re.I)
    if m:
        p.issuance_date = _parse_dmy(m.group(1))

    m = re.search(
        r"Policy\s+Period.*?(\d{2}/\d{2}/\d{4})\s+(?:To|to)\s+(?:\d{2}:\d{2}\s*hrs\s+on\s+)?(\d{2}/\d{2}/\d{4})",
        full,
        re.I | re.S,
    )
    if not m:
        m = re.search(r"for\s+period\s+(\d{2}-[A-Za-z]{3}-\d{4})\s+to\s+(\d{2}-[A-Za-z]{3}-\d{4})", full, re.I)
    if m:
        p.period_start = _parse_dmy(m.group(1))
        p.expiry_date = _parse_dmy(m.group(2))
        p.next_premium_date = p.expiry_date

    # Sum Insured & Multiplier
    m = re.search(r"Base\s+Sum\s+Insured[^\d]{0,12}([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.sum_assured = _clean_num(m.group(1))
    m = re.search(r"Multiplier\s+Benefit\s+SI[^\d]{0,12}([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.multiplier_benefit = _clean_num(m.group(1))
    m = re.search(r"Total\s+Sum\s+Insured[^\d]{0,12}([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.total_sum_insured = _clean_num(m.group(1))
    if not p.sum_assured and p.total_sum_insured:
        p.sum_assured = p.total_sum_insured

    # Premiums
    m = re.search(r"Net\s+Premium\s+([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.net_premium = _clean_num(m.group(1))
    m = re.search(r"Discounts\s+([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.discount_amount = _clean_num(m.group(1))
    m = re.search(r"Gross\s+Premium\s+([\d,]+(?:\.\d+)?)", full, re.I)
    if not m:
        m = re.search(r"paid\s+Rs\.?\s*([\d,]+(?:\.\d+)?)\s*\(", full, re.I)
    if m:
        p.premium_amount = _clean_num(m.group(1))

    # Deductible / Co-pay / Restore / PED
    m = re.search(r"\bDeductible\s+([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.deductible = _clean_num(m.group(1))
    m = re.search(r"Co-?payment\s*%?\s+([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.copay_percent = _clean_num(m.group(1))
    if re.search(r"Unlimited\s+Restore\s+Benefit\s+Yes\b", full, re.I):
        p.restoration_benefit = "Unlimited Restore (100% Base SI per claim)"
    elif re.search(r"Restore\s+Benefit\s+100%", full, re.I):
        p.restoration_benefit = "100% Base SI"
    m = re.search(r"Pre-existing\s+diseases\s*:\s*Covered\s+after\s+(\d+)\s+months", full, re.I)
    if m:
        p.ped_waiting_months = int(m.group(1))

    # Nominee
    m = re.search(
        r"Nominee\s+Name\s*:\s*([A-Za-z\s.]+?)\s+Relationship\s+to\s+Policyholder\s*:\s*([A-Za-z\s]+?)(?:\r|\n|$)",
        full,
        re.I,
    )
    if m:
        p.nominee_name = _title_name(m.group(1))
        p.nominee_relationship = m.group(2).strip().title()

    # Member 1 (primary insured)
    member_id = None
    member_name = p.policy_owner
    m_mem = re.search(r"Member\s+1\s*\r?\n?\s*([A-Z][A-Z\s.]{2,50}?)\s*/\s*(\d{8,20})", full)
    if m_mem:
        member_name = _title_name(m_mem.group(1)) or member_name
        member_id = m_mem.group(2).strip()
    dob = None
    m_dob = re.search(r"Date\s+of\s+Birth\s*\(Age\)\s+(\d{2}/\d{2}/\d{4})", full, re.I)
    if m_dob:
        dob = _parse_dmy(m_dob.group(1))
    rel = "self"
    m_rel = re.search(r"Relationship\s+to\s+Policy\s+Holder\s+([A-Za-z]+)", full, re.I)
    if m_rel:
        rel_raw = m_rel.group(1).strip().lower()
        rel = rel_raw if rel_raw in ("self", "spouse", "child", "parent", "other") else "self"

    if member_name:
        p.members.append(
            ParsedPolicyMember(
                person_name=member_name,
                relationship=rel,
                member_id=member_id,
                date_of_birth=dob,
                individual_sum_insured=p.sum_assured,
            )
        )

    return p


def parse_insurance_policy_pdf(file: Path) -> ParsedInsurancePolicy | None:
    """
    Parse an Indian health insurance policy schedule PDF.
    Returns ParsedInsurancePolicy if recognized, or None otherwise.
    """
    if file.suffix.lower() != ".pdf" or not file.exists():
        return None
    with pdfplumber.open(file) as pdf:
        if not pdf.pages:
            return None
        pages_text = [page.extract_text() or "" for page in pdf.pages[:4]]
    joined = "\n".join(pages_text).lower()
    if "hdfc ergo" in joined and ("optima" in joined or "policy schedule" in joined or "sum insured" in joined):
        return _parse_hdfc_ergo(pages_text)
    return None
