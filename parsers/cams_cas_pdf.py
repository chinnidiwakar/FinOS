"""
Shared shape for a single mutual fund holding, as reported by CAMS/KFintech
(folio-level unit balance + valuation). Fed into sync/cams_sync.py::sync_cams_cas
by sync/mfcentral_sync.py, which is the only producer of this shape since the
CAMS CAS PDF/email ingestion path was retired 2026-08-07 (see CLAUDE.md —
a stale re-surfaced statement email silently overwrote current holdings via
this path's lack of a staleness guard; MFCentral's live portfolio API is now
the sole mutual fund sync source).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass
class ParsedMFHolding:
    folio_no: str
    isin: str
    scheme_name: str
    registrar: str      # "CAMS" or "KFINTECH"
    cost_value: Decimal
    units: Decimal
    nav_date: date
    nav: Decimal
    market_value: Decimal
