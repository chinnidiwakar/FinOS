"""Fix the EMI seed rule: match real EMI debits, not the "EMI-eligible" badge.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-12

The original seed rule was a bare `contains "EMI"`, so every HDFC purchase that
the statement prefixes with the EMI-*eligible* marker ("EMI OLIVAHYDERABAD")
was classified as an EMI transaction (and it also matched PREMIUM/EMIRATES).
Genuine EMI rows look like "OFFUS EMI,INT NBR:…" or "EMI,PRIN NB:…".

This updates the existing global seed rule and resets the auto-categorised rows
that were really just EMI-eligible purchases. Manual (`user_category`) and
"not my money" (`nature`) rows are never touched; reset rows fall back to
needs-review so rules/LLM can reclassify them.
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

_OLD_PATTERN = "EMI"
_NEW_PATTERN = (
    r"\b(?:OFFUS|AGGREGATOR)\s+EMI\b"
    r"|\bEMI\b\s*[,:]"
    r"|\bEMI\b\s*[#/-]?\s*\d"
    r"|\bEMI\s+(?:CONVERSION|DEBIT|PRINCIPAL|INTEREST|PROCNG|PROCESSING|FEE|CHARGES|TXN|TRANSACTION)\b"
)

# A leading "EMI " marker followed by a merchant name is the eligibility badge,
# not a transaction type. Genuine leading-EMI rows (EMI,INT / EMI 123 / EMI
# CONVERSION) are excluded by the second predicate.
_ELIGIBILITY_MARKER = r"^EMI[[:space:]]+[[:alpha:]]"
_GENUINE_EMI_LEAD = (
    r"^EMI[[:space:]]+(CONVERSION|DEBIT|PRINCIPAL|INTEREST|PROCNG|PROCESSING|FEE|CHARGES|TXN|TRANSACTION)"
    r"([[:space:]]|$|[,:])"
)


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE category_rules "
            "SET pattern = :new_pattern, pattern_type = 'regex' "
            "WHERE source = 'seed' AND category = 'EMI' "
            "AND pattern_type = 'contains' AND lower(pattern) = :old_pattern"
        ).bindparams(new_pattern=_NEW_PATTERN, old_pattern=_OLD_PATTERN.lower())
    )

    op.execute(
        sa.text(
            "UPDATE transactions "
            "SET category = NULL, needs_review = true "
            "WHERE category = 'EMI' "
            "AND user_category IS NULL "
            "AND nature IS NULL "
            "AND description_raw ~* :marker "
            "AND description_raw !~* :genuine"
        ).bindparams(marker=_ELIGIBILITY_MARKER, genuine=_GENUINE_EMI_LEAD)
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE category_rules "
            "SET pattern = :old_pattern, pattern_type = 'contains' "
            "WHERE source = 'seed' AND category = 'EMI' AND pattern_type = 'regex' "
            "AND pattern = :new_pattern"
        ).bindparams(old_pattern=_OLD_PATTERN, new_pattern=_NEW_PATTERN)
    )
    # Cleared categories are not restored — the rows were misclassified.
