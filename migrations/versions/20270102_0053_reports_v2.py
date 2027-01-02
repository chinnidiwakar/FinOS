"""Reports v2: saved report presets + cached monthly snapshots.

Revision ID: 0053
Revises: 0052
Create Date: 2027-01-02
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_presets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "person_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("persons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("report_type", sa.String(length=40), nullable=False, server_default="overview"),
        sa.Column("params", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.UniqueConstraint("person_id", "name", name="uq_report_presets_person_name"),
    )
    op.create_index("ix_report_presets_person_id", "report_presets", ["person_id"])

    op.create_table(
        "report_monthly_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "person_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("persons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("income", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("expense", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("net", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("savings_rate", sa.Numeric(10, 2), nullable=True),
        sa.Column("net_worth", sa.Numeric(18, 4), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.UniqueConstraint(
            "person_id", "month", name="uq_report_monthly_snapshots_person_month"
        ),
    )
    op.create_index(
        "ix_report_monthly_snapshots_person_month",
        "report_monthly_snapshots",
        ["person_id", "month"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_report_monthly_snapshots_person_month", table_name="report_monthly_snapshots"
    )
    op.drop_table("report_monthly_snapshots")
    op.drop_index("ix_report_presets_person_id", table_name="report_presets")
    op.drop_table("report_presets")
