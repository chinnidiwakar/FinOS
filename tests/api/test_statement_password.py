"""
Tests for api/services/statement_password.py — candidate password generation.

All tests are pure-Python (no DB, no PDFs). They verify:
  - Bank-specific schemes for ICICI / Axis / HDFC
  - Both letter-case variants emitted
  - Name-on-card override beats profile name
  - Explicit password override is tried first
  - Spaces and periods stripped from name before tokenising
  - A second synthetic user proves nothing is hardcoded
  - Unknown bank falls back to all common schemes
"""

from datetime import date


from api.services.statement_password import candidate_passwords, _name_token, _ddmm, _ddmmyyyy


# ── Helper unit tests ─────────────────────────────────────────────────────────

class TestNameToken:
    def test_plain_name(self):              assert _name_token("Rohan") == "Roha"
    def test_takes_first_four(self):        assert _name_token("Rohanabh Kumar") == "Roha"
    def test_strips_spaces(self):           assert _name_token("R O H A") == "ROHA"
    def test_strips_periods(self):          assert _name_token("C.K. Ajay Kumar") == "CKAj"
    def test_short_name_clipped(self):      assert _name_token("Ali") == "Ali"
    def test_empty(self):                   assert _name_token("") == ""
    def test_custom_n(self):                assert _name_token("Rohanabh", 3) == "Roh"


class TestDdmm:
    def test_single_digit_day_month(self):
        assert _ddmm(date(2001, 3, 5)) == "0503"

    def test_double_digit(self):
        assert _ddmm(date(2001, 11, 25)) == "2511"

    def test_example_date(self):
        assert _ddmm(date(1990, 3, 15)) == "1503"

    def test_ddmmyyyy(self):
        assert _ddmmyyyy(date(1990, 3, 15)) == "15031990"


# ── ICICI ─────────────────────────────────────────────────────────────────────

class TestIciciCandidates:
    _dob = date(1990, 3, 15)  # synthetic DOB used in tests

    def test_lowercase_first(self):
        cands = candidate_passwords("icici", "Rohan Verma", self._dob, None)
        assert cands[0] == "roha1503"

    def test_includes_uppercase_variant(self):
        cands = candidate_passwords("icici", "Rohan Verma", self._dob, None)
        assert "ROHA1503" in cands

    def test_name_on_card_override_beats_profile(self):
        cands = candidate_passwords("icici", "Rohan Verma", self._dob, None,
                                    override={"name_on_card": "Rohanish Verma"})
        assert cands[0] == "roha1503"  # same first-4 in this case
        # But with a distinct name override the token changes
        cands2 = candidate_passwords("icici", "Rohan Verma", self._dob, None,
                                     override={"name_on_card": "C.K. Ajay Kumar"})
        assert "ckaj1503" in cands2

    def test_explicit_password_first(self):
        cands = candidate_passwords("icici", "Rohan Verma", self._dob, None,
                                    override={"password": "mySecret123"})
        assert cands[0] == "mySecret123"
        assert "roha1503" in cands  # derived still present

    def test_no_dob_no_derived(self):
        cands = candidate_passwords("icici", "Rohan Verma", None, None)
        assert cands == []

    def test_last4_variant_included(self):
        cands = candidate_passwords("icici", "Rohan Verma", self._dob, "1234")
        assert "roha1234" in cands or "ROHA1234" in cands

    def test_synthetic_user_ckaj(self):
        # C.K. Ajay Kumar, DOB 11-Feb-1985 → token "CKAJ", ddmm "1102"
        dob = date(1985, 2, 11)
        cands = candidate_passwords("icici", "C.K. Ajay Kumar", dob, None)
        assert "ckaj1102" in cands
        assert "CKAJ1102" in cands

    def test_no_duplicates(self):
        cands = candidate_passwords("icici", "Rohan Verma", self._dob, "1503")
        assert len(cands) == len(set(cands))


# ── Axis ──────────────────────────────────────────────────────────────────────

class TestAxisCandidates:
    _dob = date(1990, 3, 15)

    def test_upper_first(self):
        cands = candidate_passwords("axis", "Rohan Verma", self._dob, None)
        assert cands[0] == "ROHA1503"

    def test_includes_lowercase_variant(self):
        cands = candidate_passwords("axis", "Rohan Verma", self._dob, None)
        assert "roha1503" in cands

    def test_last4_option(self):
        cands = candidate_passwords("axis", "Rohan Verma", self._dob, "5678")
        assert "ROHA5678" in cands

    def test_explicit_override_first(self):
        cands = candidate_passwords("axis", "Rohan Verma", self._dob, None,
                                    override={"password": "secret"})
        assert cands[0] == "secret"

    def test_synthetic_user(self):
        dob = date(1985, 2, 11)
        cands = candidate_passwords("AXIS", "C.K. Ajay Kumar", dob, None)  # case-insensitive
        assert "CKAJ1102" in cands


# ── HDFC ──────────────────────────────────────────────────────────────────────

class TestHdfcCandidates:
    _dob = date(1990, 3, 15)

    def test_upper_first(self):
        cands = candidate_passwords("hdfc", "Rohan Verma", self._dob, None)
        assert cands[0] == "ROHA1503"

    def test_includes_lowercase(self):
        cands = candidate_passwords("hdfc", "Rohan Verma", self._dob, None)
        assert "roha1503" in cands

    def test_case_insensitive_bank(self):
        c1 = candidate_passwords("hdfc", "Rohan", self._dob, None)
        c2 = candidate_passwords("HDFC Bank", "Rohan", self._dob, None)
        assert set(c1) == set(c2)

    def test_ddmmyyyy_variant_present(self):
        cands = candidate_passwords("hdfc", "Rohan Verma", self._dob, None)
        assert "ROHA15031990" in cands or "roha15031990" in cands

    def test_no_duplicates(self):
        cands = candidate_passwords("hdfc", "Rohan Verma", self._dob, "4321")
        assert len(cands) == len(set(cands))


# ── SBI Card ──────────────────────────────────────────────────────────────────
#
# SBI Card (PULSE / Cashback / …) passwords are DDMMYYYY + last4 and, unlike the
# other banks, do NOT use the cardholder name — so they must still derive when
# name is empty.

class TestSbiCardCandidates:
    _dob = date(1990, 3, 15)   # → DDMM 1503, DDMMYYYY 15031990

    def test_ddmmyyyy_plus_last4_first(self):
        cands = candidate_passwords("sbi card", "", self._dob, "5172")
        assert cands[0] == "150319905172"

    def test_name_not_required(self):
        assert candidate_passwords("sbi card", "", self._dob, "5172")

    def test_missing_last4_still_derives(self):
        cands = candidate_passwords("sbi", "", self._dob, None)
        assert "15031990" in cands

    def test_missing_dob_still_derives(self):
        cands = candidate_passwords("sbi", "", None, "5172")
        assert cands and all(isinstance(c, str) for c in cands)

    def test_no_duplicates(self):
        cands = candidate_passwords("sbi card", "", self._dob, "1503")
        assert len(cands) == len(set(cands))

    def test_override_still_first(self):
        cands = candidate_passwords(
            "sbi card", "", self._dob, "5172", override={"password": "pw123"},
        )
        assert cands[0] == "pw123"


# ── Unknown bank fallback ─────────────────────────────────────────────────────

class TestUnknownBank:
    def test_emits_common_combos(self):
        dob = date(1990, 3, 15)
        cands = candidate_passwords("kotakbank", "Rohan Verma", dob, None)
        assert "ROHA1503" in cands
        assert "roha1503" in cands

    def test_empty_name_returns_override_only(self):
        cands = candidate_passwords("kotakbank", "", date(1990, 3, 15), None,
                                    override={"password": "only_this"})
        assert cands == ["only_this"]
