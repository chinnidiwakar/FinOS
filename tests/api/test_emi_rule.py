"""
EMI classification: a real EMI debit vs the statement's "EMI-eligible" badge.

HDFC prefixes EMI-eligible *purchases* with a leading "EMI " (e.g.
"EMI OLIVAHYDERABAD"), while genuine EMI rows look like "OFFUS EMI,INT NBR:…"
or "EMI,PRIN NB:…". The old bare `contains "EMI"` seed rule classified every
eligible purchase as EMI (and matched PREMIUM/EMIRATES too).
"""

import pytest

from api.models.transactions import CategoryRule
from api.services.categorization import _matches

_RULE = CategoryRule(
    pattern=(
        r"\b(?:OFFUS|AGGREGATOR)\s+EMI\b"
        r"|\bEMI\b\s*[,:]"
        r"|\bEMI\b\s*[#/-]?\s*\d"
        r"|\bEMI\s+(?:CONVERSION|DEBIT|PRINCIPAL|INTEREST|PROCNG|PROCESSING|FEE|CHARGES|TXN|TRANSACTION)\b"
    ),
    pattern_type="regex",
)


@pytest.mark.parametrize("desc", [
    "OFFUS EMI,INT NBR:01,00000147954119 (Ref# 09999999981118008229528)",
    "OFFUS EMI,PRIN NB:02,00000145730378 (Ref# 09999999981118008229494)",
    "OFFUS EMI,PROCNG FEE,00000000001479 (Ref# 09999999981106001823462)",
    "EMI,INT NBR:01,00000147954119",
    "AGGREGATOR EMI - OFFUS CREDIT",
    "EMI 1234567890",
    "EMI CONVERSION CHARGES",
])
def test_real_emi_narrations_match(desc):
    assert _matches(_RULE, desc) is True


@pytest.mark.parametrize("desc", [
    "EMI OLIVAHYDERABAD",
    "EMI VYSYARAJU JEWELLERSVISAKHAPATNA",
    "EMI AMAZON PAY INDIA PRIVABangalore",
    "EMI WWW AMAZON INGURGAON",
    "EMI LIFEINSURANCMUMBAI",
    "AMAZON PAY INDIA PR Bangalore IN (Pay in EMIs)",
    "YOUTUBE PREMIUM",
    "EMIRATES AIR",
])
def test_eligibility_marker_and_substrings_do_not_match(desc):
    assert _matches(_RULE, desc) is False
