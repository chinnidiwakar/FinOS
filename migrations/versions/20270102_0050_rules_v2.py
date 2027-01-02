"""Rules engine v2: groups, condition/action trees, and run logs.

Revision ID: 0050
Revises: 0049
Create Date: 2027-01-02

- `rule_groups`: named person-scoped groups for ordering rules.
- `category_rules`: `group_id`, `position`, `label`, `conditions` JSONB
  (nested AND/OR condition tree), `actions` JSONB (ordered action list). Legacy
  `pattern` / `pattern_type` / `merchant_clean` / `amount_*` columns remain and
  are dual-written so older clients keep working.
- `rule_run_logs`: per-run aggregate rows (rule_id NULL) + per-matched-rule rows
  for run history / rule health.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rule_groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "person_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("persons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.UniqueConstraint("person_id", "name", name="uq_rule_groups_person_name"),
    )
    op.create_index("ix_rule_groups_person_id", "rule_groups", ["person_id"])

    op.add_column(
        "category_rules",
        sa.Column("group_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "category_rules",
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("category_rules", sa.Column("label", sa.String(length=120), nullable=True))
    op.add_column("category_rules", sa.Column("conditions", postgresql.JSONB(), nullable=True))
    op.add_column("category_rules", sa.Column("actions", postgresql.JSONB(), nullable=True))
    op.create_foreign_key(
        "fk_category_rules_group_id",
        "category_rules",
        "rule_groups",
        ["group_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "rule_run_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "person_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("persons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("category_rules.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("trigger", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("changed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_rule_run_logs_person_started", "rule_run_logs", ["person_id", "started_at"]
    )
    op.create_index("ix_rule_run_logs_rule_id", "rule_run_logs", ["rule_id"])


def downgrade() -> None:
    op.drop_index("ix_rule_run_logs_rule_id", table_name="rule_run_logs")
    op.drop_index("ix_rule_run_logs_person_started", table_name="rule_run_logs")
    op.drop_table("rule_run_logs")
    op.drop_constraint("fk_category_rules_group_id", "category_rules", type_="foreignkey")
    op.drop_column("category_rules", "actions")
    op.drop_column("category_rules", "conditions")
    op.drop_column("category_rules", "label")
    op.drop_column("category_rules", "position")
    op.drop_column("category_rules", "group_id")
    op.drop_index("ix_rule_groups_person_id", table_name="rule_groups")
    op.drop_table("rule_groups")
