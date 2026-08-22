"""
Tests for the HDFC combined-statement UPI narration ref pattern.

Found while verifying the HDFC combined statement parser against real prod
data: the narration shape (UPI-<masked vpa/acct>-<IFSC>-<12-digit ref>-<desc>)
wasn't recognized by any existing pattern, so txn_ref stayed empty and
Tier-0 dedup couldn't catch re-ingested duplicates of transactions already
present from the older TXT-statement path.
"""

from parsers.reference import extract_reference_value


def test_hdfc_combined_statement_two_segments_before_ref():
    assert extract_reference_value(
        "UPI-XXXXXXXXXX0051-HDFC0000001-030990022598-PAYMENT FROM PHONE"
    ) == "030990022598"


def test_hdfc_combined_statement_three_segments_before_ref():
    assert extract_reference_value(
        "UPI-DEEPAK MALHOTRA-9812340003@PTYES-CNRB0000033-302551164845-SENT USING PAYTM U"
    ) == "302551164845"


def test_hdfc_combined_statement_ref_followed_by_alphanumeric_segment():
    # The trailing segment ("3999089D68288036") starts with digits before a
    # letter — must not confuse the boundary check on the ref segment itself.
    assert extract_reference_value(
        "UPI-BROKENTUSK TECHNOLOG-SETUVERIFY@CITIBANK-CITI0RTGSMI-613999894421-3999089D68288036"
    ) == "613999894421"


def test_quarterly_interest_credit_has_no_upi_ref():
    # Sanity check: a non-UPI narration with an unrelated 17-digit "Ref" must
    # not be mistaken for a 12-digit UPI RRN.
    assert extract_reference_value(
        "QUARTERLY INTEREST CREDIT 50300742122261 Value Dt 22/04/2026 Ref 3304220260422760"
    ) is None


def test_kotak_simple_upi_ref_still_matches_immediately():
    # The existing zero-segment form (Kotak's "Chq/Ref. No." column) must
    # keep matching via the earlier, more specific pattern.
    assert extract_reference_value("UPI-612499617287") == "612499617287"


def test_imps_to_id_trailing_parenthetical_ref():
    # Found in prod 2026-07-11: this narration shape's ref sits in a trailing
    # "(ref)" instead of immediately after "IMPS/", so it was never extracted
    # at all — Tier-0 dedup couldn't match it against the ref-bearing copy of
    # the same real transaction ("IMPS/P2A/615118625493/SunitaRao/..."),
    # and a real ₹30,000 payment landed as two separate transaction rows.
    assert extract_reference_value(
        "IMPS TO ID: SUNITARAO (615118625493)"
    ) == "615118625493"
