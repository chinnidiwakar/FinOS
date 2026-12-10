"""Insurance & Policies Phase 1 core tables and provenance tracking.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "insurance_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("policy_number_encrypted", sa.String(), nullable=True),
        sa.Column("policy_number_masked", sa.String(), nullable=True),
        sa.Column("policy_name", sa.String(), nullable=False),
        sa.Column("policy_category", sa.String(), nullable=False),
        sa.Column("policy_type", sa.String(), nullable=False),
        sa.Column("policy_owner", sa.String(), nullable=False),
        sa.Column("commencement_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("maturity_date", sa.Date(), nullable=True),
        sa.Column("sum_assured", sa.Numeric(18, 2), nullable=True),
        sa.Column("premium_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("premium_frequency", sa.String(), nullable=False, server_default="yearly"),
        sa.Column("next_premium_date", sa.Date(), nullable=True),
        sa.Column("grace_period_days", sa.Integer(), nullable=True),
        sa.Column("policy_status", sa.String(), nullable=False, server_default="active"),
        sa.Column("currency", sa.String(), nullable=False, server_default="INR"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_insurance_policies_person_id", "insurance_policies", ["person_id"])
    op.create_index("ix_insurance_policies_person_status", "insurance_policies", ["person_id", "policy_status"])
    op.create_index("ix_insurance_policies_person_category", "insurance_policies", ["person_id", "policy_category"])

    op.create_table(
        "health_policy_details",
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("total_sum_insured", sa.Numeric(18, 2), nullable=True),
        sa.Column("individual_sum_insured", sa.Numeric(18, 2), nullable=True),
        sa.Column("floater_sum_insured", sa.Numeric(18, 2), nullable=True),
        sa.Column("room_rent_limit", sa.String(), nullable=True),
        sa.Column("icu_limit", sa.String(), nullable=True),
        sa.Column("co_payment_percentage", sa.Numeric(5, 2), nullable=True),
        sa.Column("deductible_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("restoration_benefit", sa.String(), nullable=True),
        sa.Column("no_claim_bonus", sa.String(), nullable=True),
        sa.Column("cumulative_bonus", sa.Numeric(18, 2), nullable=True),
        sa.Column("pre_existing_disease_waiting_period", sa.String(), nullable=True),
        sa.Column("specific_disease_waiting_period", sa.String(), nullable=True),
        sa.Column("initial_waiting_period", sa.String(), nullable=True),
        sa.Column("domiciliary_cover", sa.Boolean(), nullable=True),
        sa.Column("day_care_cover", sa.Boolean(), nullable=True),
        sa.Column("ambulance_cover", sa.String(), nullable=True),
        sa.Column("maternity_cover", sa.String(), nullable=True),
        sa.Column("organ_donor_cover", sa.Boolean(), nullable=True),
        sa.Column("consumables_cover", sa.Boolean(), nullable=True),
        sa.Column("network_hospital_information", sa.Text(), nullable=True),
        sa.Column("policy_wording_version", sa.String(), nullable=True),
        sa.Column("policy_wording_document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("additional_details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )

    op.create_table(
        "life_policy_details",
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("plan_name", sa.String(), nullable=True),
        sa.Column("plan_number", sa.String(), nullable=True),
        sa.Column("basic_sum_assured", sa.Numeric(18, 2), nullable=True),
        sa.Column("policy_term_years", sa.Integer(), nullable=True),
        sa.Column("premium_paying_term_years", sa.Integer(), nullable=True),
        sa.Column("commencement_age", sa.Integer(), nullable=True),
        sa.Column("maturity_age", sa.Integer(), nullable=True),
        sa.Column("guaranteed_benefits", sa.Text(), nullable=True),
        sa.Column("declared_bonus", sa.Numeric(18, 2), nullable=True),
        sa.Column("vested_bonus", sa.Numeric(18, 2), nullable=True),
        sa.Column("terminal_bonus", sa.Numeric(18, 2), nullable=True),
        sa.Column("survival_benefits", sa.Text(), nullable=True),
        sa.Column("maturity_benefit_estimate", sa.Numeric(18, 2), nullable=True),
        sa.Column("surrender_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("loan_eligibility", sa.Boolean(), nullable=True),
        sa.Column("loan_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("nominee_information", sa.Text(), nullable=True),
        sa.Column("additional_details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )

    op.create_table(
        "policy_insured_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("linked_person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="SET NULL"), nullable=True),
        sa.Column("person_name", sa.String(), nullable=False),
        sa.Column("relationship", sa.String(), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("member_type", sa.String(), nullable=True),
        sa.Column("individual_sum_insured", sa.Numeric(18, 2), nullable=True),
        sa.Column("coverage_start_date", sa.Date(), nullable=True),
        sa.Column("coverage_end_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_policy_insured_members_policy_id", "policy_insured_members", ["policy_id"])

    op.create_table(
        "policy_data_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_name", sa.String(), nullable=False),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_reference", sa.String(), nullable=True),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confidence_score", sa.Numeric(4, 3), nullable=True),
        sa.Column("verification_status", sa.String(), nullable=False, server_default="unverified"),
        sa.Column("extracted_value", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_policy_data_sources_policy_field", "policy_data_sources", ["policy_id", "field_name"])

    op.create_table(
        "policy_verification_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_name", sa.String(), nullable=False),
        sa.Column("previous_value", sa.Text(), nullable=True),
        sa.Column("proposed_value", sa.Text(), nullable=True),
        sa.Column("accepted_value", sa.Text(), nullable=True),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_reference", sa.String(), nullable=True),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.String(), nullable=True),
        sa.Column("verification_status", sa.String(), nullable=False, server_default="unverified"),
    )
    op.create_index("ix_policy_verification_events_policy_id", "policy_verification_events", ["policy_id"])


def downgrade() -> None:
    op.drop_index("ix_policy_verification_events_policy_id", table_name="policy_verification_events")
    op.drop_table("policy_verification_events")
    op.drop_index("ix_policy_data_sources_policy_field", table_name="policy_data_sources")
    op.drop_table("policy_data_sources")
    op.drop_index("ix_policy_insured_members_policy_id", table_name="policy_insured_members")
    op.drop_table("policy_insured_members")
    op.drop_table("life_policy_details")
    op.drop_table("health_policy_details")
    op.drop_index("ix_insurance_policies_person_category", table_name="insurance_policies")
    op.drop_index("ix_insurance_policies_person_status", table_name="insurance_policies")
    op.drop_index("ix_insurance_policies_person_id", table_name="insurance_policies")
    op.drop_table("insurance_policies")
