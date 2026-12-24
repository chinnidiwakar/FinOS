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
try:
    from pdfplumber.utils.exceptions import PdfminerException
except ImportError:
    try:
        from pdfminer.pdfdocument import PDFPasswordIncorrect as PdfminerException
    except ImportError:
        PdfminerException = Exception  # type: ignore[assignment,misc]


class PDFPasswordRequiredError(Exception):
    """Raised when a policy PDF is encrypted and no valid password was supplied."""


class PDFScannedError(Exception):
    """Raised when a policy PDF is unencrypted but contains no extractable text."""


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


_LIC_MODE_MAP = {
    "yly": "yearly",
    "yearly": "yearly",
    "annual": "yearly",
    "hly": "half_yearly",
    "half-yearly": "half_yearly",
    "half yearly": "half_yearly",
    "qly": "quarterly",
    "quarterly": "quarterly",
    "mly": "monthly",
    "monthly": "monthly",
    "nach": "monthly",
    "single": "single",
    "sgl": "single",
}

_LIC_PLAN_NAMES = {
    "845": "Jeevan Umang",
    "945": "Jeevan Umang",
    "894": "Jeevan Utsav",
    "871": "Jeevan Utsav",
    "914": "New Endowment Plan",
    "915": "New Jeevan Anand",
    "933": "Jeevan Lakshya",
    "936": "Jeevan Labh",
    "854": "Tech Term",
    "855": "Jeevan Amar",
}


def _parse_lic_mmyy(mmyy: str | None, doc_iso: str | None) -> str | None:
    """Convert LIC 'MM/YY' (e.g. '10/21') into an ISO date using D.O.C.'s day."""
    if not mmyy:
        return None
    m = re.match(r"^\s*(\d{2})/(\d{2,4})\s*$", mmyy)
    if not m:
        return None
    month = int(m.group(1))
    yr = int(m.group(2))
    year = 2000 + yr if yr < 100 else yr
    day = 1
    if doc_iso:
        try:
            day = date.fromisoformat(doc_iso).day
        except ValueError:
            day = 1
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return date(year, month, 1).isoformat()


def _parse_lic_renewal_receipt(pages_text: list[str]) -> ParsedInsurancePolicy:
    full = "\n".join(pages_text)
    p = ParsedInsurancePolicy(
        provider="LIC of India",
        policy_category="life",
        policy_type="endowment",
        premium_frequency="yearly",
    )

    # Receipt / payment date: "Date ( Time ): 18/10/2020 ( 20:20:09 )"
    m = re.search(r"Date\s*\(\s*Time\s*\)\s*:?\s*(\d{2}/\d{2}/\d{4})", full, re.I)
    if m:
        p.issuance_date = _parse_dmy(m.group(1))

    # Policyholder name: "Smt./Ms./Shri : <Name>"
    m = re.search(r"Smt\.?\s*/\s*Ms\.?\s*/\s*Shri\s*:?\s*([^\r\n]+)", full, re.I)
    if m:
        p.policy_owner = _title_name(m.group(1))

    # Row 1: Policy No | Plan / Term | Inst. Premium | No Of Inst | Total Premium | CGST | Branch
    m1 = re.search(
        r"(?m)^\s*(\d{8,12})\s+(\d{3})\s*/\s*(\d{1,3})\s+([\d,]+\.\d{2})\s+\d+\s+([\d,]+\.\d{2})",
        full,
    )
    if m1:
        p.policy_number = m1.group(1)
        plan_code, term = m1.group(2), m1.group(3)
        plan_title = _LIC_PLAN_NAMES.get(plan_code)
        p.policy_name = f"LIC {plan_title} (Plan {plan_code}/{term})" if plan_title else f"LIC Plan {plan_code}/{term}"
        p.net_premium = _clean_num(m1.group(4))
        p.premium_amount = _clean_num(m1.group(5))

    # Row 2: <Name> | D.O.C. | Mode | Due From | Late Fee | SGST | Next Due
    m2 = re.search(
        r"(?m)^(?P<name>[A-Za-z][A-Za-z\s.]{1,50}?)\s+(?P<doc>\d{2}/\d{2}/\d{4})\s+(?P<mode>YLY|HLY|QLY|MLY|NACH|SINGLE|SGL)\s+\d{2}/\d{2}\s+[\d,]+\.\d{2}\s+[\d,]+\.\d{2}\s+(?P<next>\d{2}/\d{2})",
        full,
        re.I,
    )
    if m2:
        if not p.policy_owner:
            p.policy_owner = _title_name(m2.group("name"))
        p.commencement_date = _parse_dmy(m2.group("doc"))
        p.premium_frequency = _LIC_MODE_MAP.get(m2.group("mode").lower(), "yearly")
        p.next_premium_date = _parse_lic_mmyy(m2.group("next"), p.commencement_date)

    # Row 3: Revival | Agency Code | Sum Assured | Due To | CD Charges | Total Amt | Reg No
    m3 = re.search(
        r"(?m)^(?:Yes|No)\s+\S+\s+([\d,]+(?:\.\d+)?)\s+\d{2}/\d{2}\s+[\d,]+\.\d{2}\s+([\d,]+\.\d{2})",
        full,
        re.I,
    )
    if m3:
        p.sum_assured = _clean_num(m3.group(1))
        p.premium_amount = _clean_num(m3.group(2))

    # Fallback Total Paid line: "Received with thanks ... 1,48,670.48"
    if not p.premium_amount:
        m = re.search(r"Received\s+with\s+thanks[^\d]{0,12}([\d,]+\.\d{2})", full, re.I)
        if m:
            p.premium_amount = _clean_num(m.group(1))

    if p.policy_owner:
        p.members.append(
            ParsedPolicyMember(
                person_name=p.policy_owner,
                relationship="self",
                individual_sum_insured=p.sum_assured,
            )
        )
    return p


def _parse_lic_policy_schedule(pages_text: list[str]) -> ParsedInsurancePolicy:
    full = "\n".join(pages_text)
    p = ParsedInsurancePolicy(
        provider="LIC of India",
        policy_category="life",
        policy_type="endowment",
        premium_frequency="yearly",
    )

    m = re.search(r"Policy\s+No\.?\s*:?\s*(\d{8,12})", full, re.I)
    if m:
        p.policy_number = m.group(1)

    m = re.search(r"(?:Plan|Table)\s*(?:No\.?|&|/)?\s*:?\s*(\d{3})(?:\s*[-/]\s*(\d{1,3}))?", full, re.I)
    if m:
        code = m.group(1)
        term = m.group(2)
        plan_title = _LIC_PLAN_NAMES.get(code)
        suffix = f"{code}/{term}" if term else code
        p.policy_name = f"LIC {plan_title} (Plan {suffix})" if plan_title else f"LIC Plan {suffix}"

    m = re.search(r"Date\s+of\s+Commencement(?:\s+of\s+(?:Policy|Risk))?\s*:?\s*(\d{2}/\d{2}/\d{4})", full, re.I)
    if m:
        p.commencement_date = _parse_dmy(m.group(1))

    m = re.search(r"Date\s+of\s+Maturity\s*:?\s*(\d{2}/\d{2}/\d{4})", full, re.I)
    if m:
        p.expiry_date = _parse_dmy(m.group(1))

    m = re.search(r"(?:Basic\s+)?Sum\s+Assured[^\d]{0,20}([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.sum_assured = _clean_num(m.group(1))

    m = re.search(r"(?:Install?ment|Instalment)\s+Premium[^\d]{0,20}([\d,]+(?:\.\d+)?)", full, re.I)
    if m:
        p.premium_amount = _clean_num(m.group(1))

    m = re.search(r"Mode\s+of\s+Payment\s*:?\s*(Yearly|Half[- ]?Yearly|Quarterly|Monthly|YLY|HLY|QLY|MLY|Single)", full, re.I)
    if m:
        p.premium_frequency = _LIC_MODE_MAP.get(m.group(1).lower().replace("  ", " "), "yearly")

    m = re.search(r"Name\s+of\s+(?:the\s+)?(?:Policy\s*Holder|Life\s+Assured)\s*:?\s*([^\r\n]+)", full, re.I)
    if m:
        p.policy_owner = _title_name(m.group(1))

    m = re.search(r"Name\s+of\s+(?:the\s+)?Nominee\s*:?\s*([^\r\n]+)", full, re.I)
    if m:
        p.nominee_name = _title_name(m.group(1))

    if p.policy_owner:
        p.members.append(
            ParsedPolicyMember(
                person_name=p.policy_owner,
                relationship="self",
                individual_sum_insured=p.sum_assured,
            )
        )
    return p


def parse_insurance_policy_pdf(
    file: Path,
    password: str | None = None,
) -> ParsedInsurancePolicy | None:
    """
    Parse an Indian health or life insurance policy / receipt PDF.
    Raises PDFPasswordRequiredError for encrypted PDFs when no valid password is supplied.
    Raises PDFScannedError for unencrypted PDFs that contain no extractable text.
    Returns ParsedInsurancePolicy if recognized, or None otherwise.
    """
    if file.suffix.lower() != ".pdf" or not file.exists():
        return None
    try:
        with pdfplumber.open(file, password=password or "") as pdf:
            if not pdf.pages:
                return None
            pages_text = [page.extract_text() or "" for page in pdf.pages[:4]]
    except PdfminerException as exc:
        err_name = type(exc.args[0]).__name__ if exc.args else ""
        if "Password" in type(exc).__name__ or "Password" in err_name or "PDFPasswordIncorrect" in str(exc):
            raise PDFPasswordRequiredError(
                "This PDF is password-protected or the supplied password was incorrect."
            ) from exc
        raise PDFPasswordRequiredError(
            "Could not open this PDF — it may be password-protected."
        ) from exc

    joined = "\n".join(pages_text).lower()
    if len(joined.strip()) < 20:
        raise PDFScannedError(
            "This PDF appears to be scanned/image-only and contains no extractable text."
        )
    if "hdfc ergo" in joined and ("optima" in joined or "policy schedule" in joined or "sum insured" in joined):
        return _parse_hdfc_ergo(pages_text)
    if "lic of india" in joined or "life insurance corporation" in joined:
        if "renewal premium receipt" in joined:
            return _parse_lic_renewal_receipt(pages_text)
        return _parse_lic_policy_schedule(pages_text)
    return None
