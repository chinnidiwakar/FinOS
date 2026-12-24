"""Unit & regression tests for sure-inspired features (#1-#11)."""

from datetime import date
from decimal import Decimal
import sys
from types import ModuleType, SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

# Allow running pure unit tests outside Docker when optional Google OAuth libs aren't installed.
if "google.oauth2.credentials" not in sys.modules:
    for _mod in (
        "google.oauth2", "google.oauth2.credentials",
        "google.auth", "google.auth.transport", "google.auth.transport.requests",
        "googleapiclient", "googleapiclient.discovery", "googleapiclient.errors",
    ):
        sys.modules.setdefault(_mod, ModuleType(_mod))
    sys.modules["google.oauth2.credentials"].Credentials = object
    sys.modules["google.auth.transport.requests"].Request = object
    sys.modules["googleapiclient.discovery"].build = lambda *a, **kw: None
    sys.modules["googleapiclient.errors"].HttpError = Exception

from api.routes.v1.attachments import _ALLOWED_EXTS
from api.routes.v1.budgets import BudgetUpsert, _month_bounds
from api.routes.v1.export import _safe_cell, _strip_csv_guard
from api.routes.v1.recurring import detect_price_changes
from api.routes.v1.splits import ReplaceSplitsRequest, SplitItemInput
from api.schemas.categories import RulePreviewRequest
from api.services.duplicate_review import _amount_tolerance, _ordered_pair


def test_budget_month_bounds_valid_and_invalid():
    m, start, end = _month_bounds("2026-02")
    assert m == "2026-02"
    assert start == date(2026, 2, 1)
    assert end == date(2026, 2, 28)

    with pytest.raises(HTTPException) as exc:
        _month_bounds("2026-13")
    assert exc.value.status_code == 422

    with pytest.raises(HTTPException):
        _month_bounds("bad")


def test_budget_upsert_validation():
    b = BudgetUpsert(category="Groceries", monthly_limit=Decimal("10000"))
    assert b.alert_threshold_pct == 80

    with pytest.raises(ValidationError):
        BudgetUpsert(category="Groceries", monthly_limit=Decimal("-5"))


def test_split_request_requires_two_positive_items():
    with pytest.raises(ValidationError):
        ReplaceSplitsRequest(splits=[SplitItemInput(amount=Decimal("100"), category="Groceries")])

    with pytest.raises(ValidationError):
        ReplaceSplitsRequest(splits=[
            SplitItemInput(amount=Decimal("0"), category="Groceries"),
            SplitItemInput(amount=Decimal("100"), category="Shopping"),
        ])

    ok = ReplaceSplitsRequest(splits=[
        SplitItemInput(amount=Decimal("60"), category="Groceries"),
        SplitItemInput(amount=Decimal("40"), category="Shopping"),
    ])
    assert len(ok.splits) == 2


def test_attachment_allowed_extensions():
    assert ".pdf" in _ALLOWED_EXTS
    assert ".png" in _ALLOWED_EXTS
    assert ".exe" not in _ALLOWED_EXTS
    assert ".sh" not in _ALLOWED_EXTS


def test_recurring_price_change_detection():
    s1 = SimpleNamespace(id=uuid4(), merchant_key="netflix", merchant_label="Netflix", typical_amount=Decimal("499.00"))
    s2 = SimpleNamespace(id=uuid4(), merchant_key="spotify", merchant_label="Spotify", typical_amount=Decimal("119.00"))
    s3 = SimpleNamespace(id=uuid4(), merchant_key="airtel", merchant_label="Airtel", typical_amount=Decimal("999.00"))

    latest = {
        "netflix": (Decimal("649.00"), date(2026, 12, 12)),   # +150 (+30%) -> ALERT
        "spotify": (Decimal("129.00"), date(2026, 12, 10)),   # +10 (< ₹20) -> ignore
        "airtel": (Decimal("999.00"), date(2026, 12, 8)),     # 0 -> ignore
    }
    alerts = detect_price_changes([s1, s2, s3], latest)
    assert len(alerts) == 1
    assert alerts[0].merchant_label == "Netflix"
    assert alerts[0].delta_amount == Decimal("150.00")
    assert alerts[0].delta_pct == pytest.approx(30.1, abs=0.1)


def test_duplicate_tolerance_and_ordering():
    ok, diff = _amount_tolerance(Decimal("-1102.00"), Decimal("-1176.00"))
    assert ok is True
    assert diff == Decimal("74.00")

    ok2, _ = _amount_tolerance(Decimal("-500.00"), Decimal("-900.00"))
    assert ok2 is False

    a, b = uuid4(), uuid4()
    assert _ordered_pair(a, b) == _ordered_pair(b, a)


def test_export_csv_formula_guard_roundtrip():
    raw = "=HYPERLINK('https://evil.test')"
    guarded = _safe_cell(raw)
    assert guarded.startswith("'")
    assert _strip_csv_guard(guarded) == raw
    assert _safe_cell(Decimal("123.45")) == "123.45"


def test_rule_preview_validates_regex():
    with pytest.raises(ValidationError):
        RulePreviewRequest(pattern="[unclosed", pattern_type="regex")
    ok = RulePreviewRequest(pattern="swiggy|zomato", pattern_type="regex")
    assert ok.limit == 10
