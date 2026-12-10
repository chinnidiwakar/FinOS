"""Insurance & Policies domain models (separate from investment holdings)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class InsurancePolicy(Base):
    """Primary insurance policy record, isolated per person."""

    __tablename__ = "insurance_policies"
    __table_args__ = (
        Index("ix_insurance_policies_person_status", "person_id", "policy_status"),
        Index("ix_insurance_policies_person_category", "person_id", "policy_category"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String, nullable=False)
    policy_number_encrypted: Mapped[str | None] = mapped_column(String)
    policy_number_masked: Mapped[str | None] = mapped_column(String)
    policy_name: Mapped[str] = mapped_column(String, nullable=False)
    policy_category: Mapped[str] = mapped_column(String, nullable=False)  # health | life | other
    policy_type: Mapped[str] = mapped_column(String, nullable=False)      # extensible product type
    policy_owner: Mapped[str] = mapped_column(String, nullable=False)

    commencement_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    maturity_date: Mapped[date | None] = mapped_column(Date)

    sum_assured: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    premium_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    premium_frequency: Mapped[str] = mapped_column(String, nullable=False, default="yearly")
    next_premium_date: Mapped[date | None] = mapped_column(Date)
    grace_period_days: Mapped[int | None] = mapped_column(Integer)
    policy_status: Mapped[str] = mapped_column(String, nullable=False, default="active")
    currency: Mapped[str] = mapped_column(String, nullable=False, default="INR")
    notes: Mapped[str | None] = mapped_column(Text)

    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class HealthPolicyDetails(Base):
    """Health-specific contractual terms; null distinguishes unavailable from zero."""

    __tablename__ = "health_policy_details"

    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), primary_key=True
    )
    total_sum_insured: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    individual_sum_insured: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    floater_sum_insured: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    room_rent_limit: Mapped[str | None] = mapped_column(String)
    icu_limit: Mapped[str | None] = mapped_column(String)
    co_payment_percentage: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    deductible_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    restoration_benefit: Mapped[str | None] = mapped_column(String)
    no_claim_bonus: Mapped[str | None] = mapped_column(String)
    cumulative_bonus: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    pre_existing_disease_waiting_period: Mapped[str | None] = mapped_column(String)
    specific_disease_waiting_period: Mapped[str | None] = mapped_column(String)
    initial_waiting_period: Mapped[str | None] = mapped_column(String)
    domiciliary_cover: Mapped[bool | None] = mapped_column(Boolean)
    day_care_cover: Mapped[bool | None] = mapped_column(Boolean)
    ambulance_cover: Mapped[str | None] = mapped_column(String)
    maternity_cover: Mapped[str | None] = mapped_column(String)
    organ_donor_cover: Mapped[bool | None] = mapped_column(Boolean)
    consumables_cover: Mapped[bool | None] = mapped_column(Boolean)
    network_hospital_information: Mapped[str | None] = mapped_column(Text)
    policy_wording_version: Mapped[str | None] = mapped_column(String)
    policy_wording_document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    additional_details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class LifePolicyDetails(Base):
    """Life & LIC-specific details distinguishing guaranteed vs estimated values."""

    __tablename__ = "life_policy_details"

    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), primary_key=True
    )
    plan_name: Mapped[str | None] = mapped_column(String)
    plan_number: Mapped[str | None] = mapped_column(String)
    basic_sum_assured: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    policy_term_years: Mapped[int | None] = mapped_column(Integer)
    premium_paying_term_years: Mapped[int | None] = mapped_column(Integer)
    commencement_age: Mapped[int | None] = mapped_column(Integer)
    maturity_age: Mapped[int | None] = mapped_column(Integer)
    guaranteed_benefits: Mapped[str | None] = mapped_column(Text)
    declared_bonus: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    vested_bonus: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    terminal_bonus: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    survival_benefits: Mapped[str | None] = mapped_column(Text)
    maturity_benefit_estimate: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    surrender_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    loan_eligibility: Mapped[bool | None] = mapped_column(Boolean)
    loan_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    nominee_information: Mapped[str | None] = mapped_column(Text)
    additional_details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class PolicyInsuredMember(Base):
    """Family members / dependants covered under a policy."""

    __tablename__ = "policy_insured_members"
    __table_args__ = (Index("ix_policy_insured_members_policy_id", "policy_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False
    )
    linked_person_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="SET NULL")
    )
    person_name: Mapped[str] = mapped_column(String, nullable=False)
    relationship: Mapped[str] = mapped_column(String, nullable=False)  # self | spouse | child | parent | other
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    member_type: Mapped[str | None] = mapped_column(String)
    individual_sum_insured: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    coverage_start_date: Mapped[date | None] = mapped_column(Date)
    coverage_end_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)


class PolicyDataSource(Base):
    """Field-level provenance tracking for each policy attribute."""

    __tablename__ = "policy_data_sources"
    __table_args__ = (Index("ix_policy_data_sources_policy_field", "policy_id", "field_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String, nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String)
    source_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    verification_status: Mapped[str] = mapped_column(String, nullable=False, default="unverified")
    extracted_value: Mapped[str | None] = mapped_column(Text)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)


class PolicyVerificationEvent(Base):
    """Immutable audit trail of field-level verification events."""

    __tablename__ = "policy_verification_events"
    __table_args__ = (Index("ix_policy_verification_events_policy_id", "policy_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String, nullable=False)
    previous_value: Mapped[str | None] = mapped_column(Text)
    proposed_value: Mapped[str | None] = mapped_column(Text)
    accepted_value: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[str | None] = mapped_column(String)
    verification_status: Mapped[str] = mapped_column(String, nullable=False, default="unverified")


class PolicyPremium(Base):
    """Expected and actual premium occurrences linked to Bills and Transactions."""

    __tablename__ = "policy_premiums"
    __table_args__ = (
        Index("ix_policy_premiums_policy_due", "policy_id", "due_date", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    actual_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    paid_date: Mapped[date | None] = mapped_column(Date)
    payment_status: Mapped[str] = mapped_column(String, nullable=False, default="upcoming")
    payment_method: Mapped[str | None] = mapped_column(String)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="SET NULL")
    )
    bill_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bills.id", ondelete="SET NULL")
    )
    receipt_document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    insurer_reference: Mapped[str | None] = mapped_column(String)
    source: Mapped[str] = mapped_column(String, nullable=False, default="schedule")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PolicyDocument(Base):
    """Metadata and private storage reference for policy documents."""

    __tablename__ = "policy_documents"
    __table_args__ = (Index("ix_policy_documents_policy_id", "policy_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False
    )
    document_type: Mapped[str] = mapped_column(String, nullable=False)
    document_name: Mapped[str] = mapped_column(String, nullable=False)
    storage_reference: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str | None] = mapped_column(String)
    file_size: Mapped[int | None] = mapped_column(Integer)
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False, default="user_upload")
    verification_status: Mapped[str] = mapped_column(String, nullable=False, default="unverified")
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
