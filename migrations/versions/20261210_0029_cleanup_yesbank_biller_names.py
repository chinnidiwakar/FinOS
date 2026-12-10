"""Clean up legacy YesBankCardPDFParser biller names in bills.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-10

Earlier YesBankCardPDFParser builds omitted `bank_name`, so `statement_ingest`
persisted bills with `biller = 'YesBankCardPDFParser ••XXXX'`. Once `bank_name`
was set to `'Yes Bank'`, re-uploading created new `'Yes Bank ••XXXX'` rows
alongside the stale ones. Delete any stale row that now has a `'Yes Bank'`
twin for the same (person_id, kind, due_date, suffix), and rename any remaining
ones in place.
"""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM bills old
        WHERE old.biller LIKE 'YesBankCardPDFParser%'
          AND EXISTS (
              SELECT 1 FROM bills nw
              WHERE nw.person_id = old.person_id
                AND nw.kind = old.kind
                AND nw.due_date = old.due_date
                AND nw.biller = replace(old.biller, 'YesBankCardPDFParser', 'Yes Bank')
          );
        """
    )
    op.execute(
        """
        UPDATE bills
        SET biller = replace(biller, 'YesBankCardPDFParser', 'Yes Bank')
        WHERE biller LIKE 'YesBankCardPDFParser%';
        """
    )


def downgrade() -> None:
    pass
