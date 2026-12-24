"""Unit tests for pure logic in Sure features #12–#14 (MFA, Loans/EMI, Retirement)."""

import importlib.util
import sys
import types
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import pyotp

if importlib.util.find_spec("google.oauth2") is None:
    for mod in (
        "google",
        "google.oauth2",
        "google.oauth2.credentials",
        "google.auth",
        "google.auth.transport",
        "google.auth.transport.requests",
        "googleapiclient",
        "googleapiclient.discovery",
        "googleapiclient.errors",
    ):
        m = types.ModuleType(mod)
        m.Credentials = MagicMock()
        m.Request = MagicMock()
        m.build = MagicMock()
        m.HttpError = Exception
        sys.modules.setdefault(mod, m)

from api.routes.v1.loans import build_amortization_schedule, calculate_emi
from api.routes.v1.mfa import (
    decrypt_mfa_secret,
    encrypt_mfa_secret,
    generate_backup_codes,
    verify_totp_or_backup,
)
from api.routes.v1.retirement import RetirementPlanInput, compute_retirement_projection


def test_mfa_secret_roundtrip_and_totp_verify(monkeypatch):
    monkeypatch.setattr("api.routes.v1.mfa.settings.encryption_key", "")
    monkeypatch.setattr("api.routes.v1.mfa.settings.secret_key", "unit-test-secret-key-1234567890")
    secret = pyotp.random_base32()
    enc = encrypt_mfa_secret(secret)
    assert enc != secret
    assert decrypt_mfa_secret(enc) == secret

    plain_codes, hashed_codes = generate_backup_codes(8)
    assert len(plain_codes) == 8
    code = pyotp.TOTP(secret).now()
    ok, remaining = verify_totp_or_backup(secret, hashed_codes, code)
    assert ok is True
    assert len(remaining) == 8

    # Consuming a backup code removes it from remaining list.
    ok_b, remaining_after = verify_totp_or_backup(secret, hashed_codes, plain_codes[0])
    assert ok_b is True
    assert len(remaining_after) == 7

    # Reusing the same backup code fails.
    ok_reuse, _ = verify_totp_or_backup(secret, remaining_after, plain_codes[0])
    assert ok_reuse is False


def test_calculate_emi_standard_and_zero_interest():
    # ₹10,00,000 @ 10% for 120 months ≈ ₹13,215.07
    emi = calculate_emi(Decimal("1000000"), Decimal("10"), 120)
    assert Decimal("13215.00") <= emi <= Decimal("13215.20")

    zero_emi = calculate_emi(Decimal("120000"), Decimal("0"), 12)
    assert zero_emi == Decimal("10000.00")


def test_amortization_schedule_reaches_zero():
    emi = calculate_emi(Decimal("500000"), Decimal("9.5"), 36)
    sched = build_amortization_schedule(Decimal("500000"), Decimal("9.5"), emi, date(2026, 1, 1), 5)
    assert 35 <= len(sched) <= 37
    assert Decimal(sched[-1]["balance"]) <= Decimal("0.01")
    total_principal = sum(Decimal(r["principal"]) for r in sched)
    assert abs(total_principal - Decimal("500000")) <= Decimal("1.00")


def test_retirement_projection_on_track_and_shortfall():
    rich_plan = RetirementPlanInput(
        current_age=30,
        retirement_age=55,
        life_expectancy=85,
        current_corpus=Decimal("5000000"),
        monthly_contribution=Decimal("100000"),
        monthly_expense_today=Decimal("50000"),
        expected_return_pct=Decimal("11"),
        inflation_pct=Decimal("6"),
        safe_withdrawal_pct=Decimal("4"),
    )
    res_rich = compute_retirement_projection(rich_plan)
    assert res_rich.years_to_retirement == 25
    assert res_rich.on_track is True
    assert res_rich.years_corpus_lasts >= 25
    assert len(res_rich.projection) == 56  # ages 30..85 inclusive

    lean_plan = RetirementPlanInput(
        current_age=45,
        retirement_age=50,
        life_expectancy=85,
        current_corpus=Decimal("200000"),
        monthly_contribution=Decimal("5000"),
        monthly_expense_today=Decimal("80000"),
        expected_return_pct=Decimal("8"),
        inflation_pct=Decimal("6"),
        safe_withdrawal_pct=Decimal("4"),
    )
    res_lean = compute_retirement_projection(lean_plan)
    assert res_lean.on_track is False
    assert res_lean.surplus_or_shortfall < 0
