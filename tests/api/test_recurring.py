"""Unit tests for api/services/recurring.py — normalize_merchant + tier classifier."""

from api.services.recurring import (
    normalize_merchant,
    series_key,
    income_series_key,
    _classify,
    _cv,
)
from api.services.recurring_sync import _parse_adjudication


# ── normalize_merchant ────────────────────────────────────────────────────────

class TestNormalizeMerchant:
    def test_wdl_tfr_upi_dr(self):
        d = "WDL TFR\nUPI/DR/609168270746/ROHIT MEHTA/UBIN/9812340002/Sent"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "UPI"
        assert "Rohit Mehta" in key or "ROHIT MEHTA".title() in key

    def test_nach_mandate(self):
        d = "DEBIT ACHDr\nNACH00000000022924 Groww"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "MANDATE"
        assert "Groww" in key

    def test_upi_p2m(self):
        d = "UPI/P2M/547236710521/CRED Club            /paymen/AXIS BANK"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "UPI"
        assert "Cred Club" in key

    def test_upi_p2a(self):
        d = "UPI/P2A/603059966696/Mrs KRITIKA SHARMA   /Happy/INDIAN BANK"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "UPI"
        assert "Kritika Sharma" in key or "Mrs Kritika Sharma" in key

    def test_bare_upi_dash_name_no_vpa_suffix(self):
        # Real example: HDFC/Yes Bank statement narrations sometimes truncate
        # to just "UPI-<NAME>" with no trailing "-<vpa>@<psp>" at all — must
        # not fall into the generic fallback (which would keep the literal
        # "UPI-" prefix baked into the key).
        d = "UPI-MANOJ KUMAR YADAV"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "UPI"
        assert key == "Manoj Kumar Yadav"

    def test_bare_upi_dash_name_still_yields_second_real_payee(self):
        d = "UPI-KAVITA YADAV"
        result = normalize_merchant(d)
        assert result is not None
        _, key = result
        assert key == "Kavita Yadav"

    def test_full_upi_dash_vpa_form_still_preferred_over_bare_branch(self):
        # A description that DOES carry the "-<vpa>@<psp>" suffix must still
        # match the more specific branch above, not the new bare-name one.
        d = "UPI-SS LIFECARE PVT LTD-PAYTMQR5CW6DH@PTYS-YESB0PTMUPI-554910705811-PAID"
        result = normalize_merchant(d)
        assert result is not None
        _, key = result
        assert "Lifecare" in key

    def test_imps_p2a_stable_across_account_mask_spacing(self):
        # Same payee, two real-world description_raw variants that differ only
        # in ref number and account-mask spacing ("X613 388" vs "X613388") —
        # both must produce the identical key, or recurring detection
        # fragments one payee into multiple series (see CLAUDE.md).
        d1 = "IMPS/P2A/618209205413/SunitaRao/X613 388/STATEBANKOFINDIA/ren"
        d2 = "IMPS/P2A/615118625493/SunitaRao/X613388/STATEBANKOFINDIA/ren"
        r1, r2 = normalize_merchant(d1), normalize_merchant(d2)
        assert r1 is not None and r2 is not None
        assert r1 == r2
        kind, key = r1
        assert kind == "UPI"
        assert key == "Sunitarao"

    def test_upi_dash_format(self):
        d = "UPI-SS LIFECARE PVT LTD-PAYTMQR5CW6DH@PTYS-YESB0PTMUPI-554910705811-PAID"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "UPI"
        assert "Lifecare" in key or "Ss Lifecare" in key

    def test_nach_ach_no_nach_prefix(self):
        d = "ACHDr HDFC Life Insurance 1234567890"
        result = normalize_merchant(d)
        assert result is not None
        kind, key = result
        assert kind == "MANDATE"

    def test_short_key_returns_none(self):
        # After normalization if key < 3 chars, should return None
        d = "WDL TFR\nUPI/DR/123456/AB/UBIN/999/"
        result = normalize_merchant(d)
        # key "Ab" is 2 chars → None
        # This may return None or a very short key depending on cleaned output
        if result is not None:
            _, key = result
            assert len(key) >= 3

    def test_whitespace_collapsed(self):
        # Embedded newlines must be collapsed before matching
        d = "DEBIT\n  ACHDr\nNACH00000000012345\n Gullak Mo"
        result = normalize_merchant(d)
        assert result is not None
        kind, _ = result
        assert kind == "MANDATE"


# ── _classify tier logic ──────────────────────────────────────────────────────

class TestClassify:
    def test_mandate_always_qualifies(self):
        assert _classify("MANDATE", None, 1.0, 1.0) == ("mandate", "high")
        assert _classify("MANDATE", 30.0, 0.1, 0.05) == ("mandate", "high")

    def test_monthly_high_confidence(self):
        result = _classify("UPI", 30.0, 0.1, 0.09)
        assert result == ("monthly", "high")

    def test_monthly_medium_confidence(self):
        result = _classify("UPI", 31.0, 0.45, 0.35)
        assert result == ("monthly", "medium")

    def test_noise_high_gap_cv(self):
        # gap-CV 1.6 like AMARPAL in analysis
        assert _classify("UPI", 14.0, 1.61, 0.65) is None

    def test_variable_amount_monthly_is_uncertain(self):
        # SBI Cards: monthly cadence but variable bill amount — no longer
        # silently dropped; surfaced as 'uncertain' for LLM/human adjudication.
        assert _classify("UPI", 21.0, 0.27, 0.98) == ("monthly", "uncertain")

    def test_pure_noise_stays_none(self):
        # Erratic gap, far from any cadence band, few observations → still None.
        assert _classify("UPI", 14.0, 1.61, 0.65, occurrences=2, months=2) is None

    def test_quarterly_high(self):
        result = _classify("UPI", 91.0, 0.1, 0.1)
        assert result is not None
        cadence, confidence = result
        assert cadence == "quarterly"
        assert confidence == "high"

    def test_annual(self):
        result = _classify("OTHER", 365.0, 0.05, 0.0)
        assert result is not None
        cadence, _ = result
        assert cadence == "annual"

    def test_not_recurring_off_cadence(self):
        # gap ~50 days → not monthly, not quarterly, not annual
        assert _classify("UPI", 50.0, 0.3, 0.1) is None


# ── series_key (merchant_clean-aware grouping key) ────────────────────────────

class TestSeriesKey:
    def test_prefers_merchant_clean_over_email_body(self):
        # Email rows carry the whole body in description_raw, keyed on the date;
        # merchant_clean is the resolved merchant and must win.
        body = "04-04-2026 Dear Rohan Verma, Here's the summary of your transaction"
        result = series_key(body, "Swiggy Limited")
        assert result is not None
        _, key, label = result
        assert key == "swiggy limited"
        assert label == "Swiggy Limited"

    def test_rejects_date_keyed_fallback(self):
        # No usable merchant_clean and the body only yields a date label → None.
        body = "01-01-2026 Dear Rohan Verma, Here's the summary of your transaction"
        assert series_key(body, None) is None

    def test_mandate_kind_from_raw_even_with_clean(self):
        # The mandate signal always comes from the raw description, never the
        # cleaned label.
        result = series_key("ACH-DR-Groww-0000NX4P11TCXXW5WO252431026644-UTIB7", None)
        assert result is not None
        kind, key, _ = result
        assert kind == "MANDATE"
        assert key == "groww"

    def test_short_truncated_merchant_clean_does_not_override_full_label(self):
        # Real SMS-carrier truncation: "SunitaRao" arrives from the SMS as
        # "Suni". Without the fix this would key as "suni", splitting off
        # from the "sunitarao" key produced by rows with no merchant_clean
        # at all — fragmenting one payee's recurring series.
        d = "IMPS/P2A/618209205413/SunitaRao/X613 388/STATEBANKOFINDIA/ren"
        result = series_key(d, "Suni")
        assert result is not None
        _, key, label = result
        assert key == "sunitarao"
        assert label == "Sunitarao"

    def test_longer_merchant_clean_still_preferred_over_raw_label(self):
        # A merchant_clean that isn't a short truncation (e.g. a real,
        # deliberately-resolved email merchant name) must still win, even if
        # it happens to be a prefix of the raw-derived label.
        d = "UPI/P2M/547236710521/Amazon Pay India Utility/paymen/AXIS BANK"
        result = series_key(d, "Amazon")
        assert result is not None
        _, key, label = result
        assert key == "amazon"
        assert label == "Amazon"

    def test_bare_vpa_merchant_clean_does_not_override_name_label(self):
        # Real example: a statement row "UPI-MANOJ KUMAR YADAV" merged with
        # an SMS/email confirmation that resolved merchant_clean to the raw
        # VPA "q384401516@ybl". The VPA isn't a human-meaningful label and
        # must not fragment this payee into a separate VPA-keyed series.
        result = series_key("UPI-MANOJ KUMAR YADAV", "q384401516@ybl")
        assert result is not None
        _, key, label = result
        assert key == "manoj kumar yadav"
        assert label == "Manoj Kumar Yadav"

    def test_bare_upi_name_and_vpa_merged_rows_share_one_key(self):
        # The two real-world shapes for the same payee (bare statement
        # narration vs. VPA-clean merged row) must collapse to one key.
        plain = series_key("UPI-KAVITA YADAV", None)
        merged = series_key("UPI-KAVITA YADAV", "q785207366@ybl")
        assert plain is not None and merged is not None
        assert plain[1] == merged[1] == "kavita yadav"

    def test_canonical_key_is_lowercase(self):
        result = series_key("UPI/P2M/547236710521/CRED Club/paymen/AXIS BANK", None)
        assert result is not None
        _, key, label = result
        assert key == key.lower()
        assert "Cred" in label


# ── normalize_merchant: ACH-DR mandate forms ──────────────────────────────────

class TestAchMandate:
    def test_ach_dr_dash_form(self):
        # SIP debit format: ACH-DR-<merchant>-<ref>
        result = normalize_merchant("ACH-DR-Groww-0000NX4P11TCXXW5WO252431026644-UTIB7")
        assert result is not None
        kind, key = result
        assert kind == "MANDATE"
        assert key == "Groww"


# ── LLM adjudication response parsing ─────────────────────────────────────────

class TestParseAdjudication:
    def test_plain_json_array(self):
        text = '[{"id": "abc", "verdict": "recurring", "cadence": "monthly", "category": "Subscription"}]'
        out = _parse_adjudication(text)
        assert out["abc"]["verdict"] == "recurring"

    def test_code_fenced(self):
        text = '```json\n[{"id": "x", "verdict": "one_off"}]\n```'
        out = _parse_adjudication(text)
        assert out["x"]["verdict"] == "one_off"

    def test_garbage_returns_empty(self):
        assert _parse_adjudication("sorry, I cannot help") == {}


# ── _cv helper ───────────────────────────────────────────────────────────────

class TestCV:
    def test_zero_variance(self):
        assert _cv([100.0, 100.0, 100.0]) == 0.0

    def test_single_value(self):
        assert _cv([500.0]) == 0.0

    def test_empty(self):
        assert _cv([]) == 0.0

    def test_high_variance(self):
        assert _cv([10.0, 1000.0, 5000.0]) > 1.0


# ── income_series_key: grouping keys for recurring credits ───────────────────

class TestIncomeSeriesKey:
    def test_salary_keyword(self):
        result = income_series_key("ACH CR SALARY ACME TECHNOLOGIES", None)
        assert result is not None
        kind, key, label = result
        assert kind == "OTHER"
        assert key == "salary"
        assert label == "Salary"

    def test_keyword_beats_merchant_clean(self):
        # A categorizer-resolved merchant label must not split a salary series
        # from rows whose descriptions are raw ("Salary" groups all of them).
        result = income_series_key("NEFT CR SALARY ACME TECHNOLOGIES", "Acme Technologies")
        assert result is not None
        _, key, label = result
        assert label == "Salary"
        assert key == "salary"

    def test_idbi_net_banking_credit_label_and_key(self):
        # IDBI's salary SMS never says "salary": group by bank + account last4.
        d = (
            "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. "
            "Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
        )
        result = income_series_key(d, None)
        assert result is not None
        kind, key, label = result
        assert kind == "OTHER"
        assert label == "IDBI Bank credit ••6953"
        assert key == "idbi bank credit 6953"

    def test_same_bank_different_accounts_split(self):
        d1 = "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. Bal INR 1.00"
        d2 = "IDBI Bank A/c NN11111 credited for INR 42000.00 through Net Banking. Bal INR 1.00"
        r1, r2 = income_series_key(d1, None), income_series_key(d2, None)
        assert r1 is not None and r2 is not None
        assert r1[1] != r2[1]

    def test_merchant_clean_used_without_keyword(self):
        result = income_series_key("NEFT CR-IFSC-PAYEE-REF", "Rajesh Kumar")
        assert result is not None
        kind, key, label = result
        assert kind == "OTHER"
        assert key == "rajesh kumar"
        assert label == "Rajesh Kumar"

    def test_pension_and_rent_received_keywords(self):
        for text, expected in [
            ("NEFT CR PENSION SBI PENSION", "Pension"),
            ("UPI CR RENT RECEIVED from tenant", "Rent Received"),
        ]:
            result = income_series_key(text, None)
            assert result is not None
            assert result[2] == expected

    def test_unknown_format_falls_back_to_description(self):
        result = income_series_key("CREDIT FROM SOME SOURCE 991001", None)
        assert result is not None
        assert result[2]
        assert result[1]


# ── Price-change alerts ignore recurring income ──────────────────────────────

def test_price_changes_skip_income_series():
    import uuid
    from decimal import Decimal as D

    from api.models.recurring import ACTIVE, RecurringSeries
    from api.routes.v1.recurring import detect_price_changes

    expense = RecurringSeries(
        id=uuid.uuid4(), person_id=uuid.uuid4(), merchant_key="netflix",
        merchant_label="Netflix", direction="expense", kind="CARD", cadence="monthly",
        confidence="high", status=ACTIVE, typical_amount=D("500"), amount_varies=False,
        occurrences=3, months_seen=3,
    )
    income = RecurringSeries(
        id=uuid.uuid4(), person_id=expense.person_id, merchant_key="salary",
        merchant_label="Salary", direction="income", kind="OTHER", cadence="monthly",
        confidence="high", status=ACTIVE, typical_amount=D("100000"), amount_varies=False,
        occurrences=3, months_seen=3,
    )
    from datetime import date
    alerts = detect_price_changes(
        [expense, income],
        {"netflix": (D("600"), date(2026, 12, 1)), "salary": (D("120000"), date(2026, 12, 1))},
    )
    assert [a.merchant_label for a in alerts] == ["Netflix"]
