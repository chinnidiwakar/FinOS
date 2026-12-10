"""Pydantic schemas for the Insurance & Policies module."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

POLICY_CATEGORIES = ("health", "life", "other")
PREMIUM_FREQUENCIES = ("monthly", "quarterly", "half_yearly", "yearly", "single")
POLICY_STATUSES = ("active", "lapsed", "surrendered", "matured", "cancelled", "unknown")
VERIFICATION_STATUSES = (
    "verified",
    "recently_updated",
    "review_due",
    "unverified",
    "conflicting_data",
    "expired_information",
    "unknown",
)
MEMBER_RELATIONSHIPS = ("self", "spouse", "child", "parent", "other")


class HealthPolicyDetailsIn(BaseModel):
    total_sum_insured: Decimal | None = None
    individual_sum_insured: Decimal | None = None
    floater_sum_insured: Decimal | None = None
    room_rent_limit: str | None = None
    icu_limit: str | None = None
    co_payment_percentage: Decimal | None = None
    deductible_amount: Decimal | None = None
    restoration_benefit: str | None = None
    no_claim_bonus: str | None = None
    cumulative_bonus: Decimal | None = None
    pre_existing_disease_waiting_period: str | None = None
    specific_disease_waiting_period: str | None = None
    initial_waiting_period: str | None = None
    domiciliary_cover: bool | None = None
    day_care_cover: bool | None = None
    ambulance_cover: str | None = None
    maternity_cover: str | None = None
    organ_donor_cover: bool | None = None
    consumables_cover: bool | None = None
    network_hospital_information: str | None = None
    policy_wording_version: str | None = None
    additional_details: dict[str, Any] = Field(default_factory=dict)


class HealthPolicyDetailsRead(HealthPolicyDetailsIn):
    policy_id: UUID
    policy_wording_document_id: UUID | None = None
    model_config = {"from_attributes": True}


class LifePolicyDetailsIn(BaseModel):
    plan_name: str | None = None
    plan_number: str | None = None
    basic_sum_assured: Decimal | None = None
    policy_term_years: int | None = None
    premium_paying_term_years: int | None = None
    commencement_age: int | None = None
    maturity_age: int | None = None
    guaranteed_benefits: str | None = None
    declared_bonus: Decimal | None = None
    vested_bonus: Decimal | None = None
    terminal_bonus: Decimal | None = None
    survival_benefits: str | None = None
    maturity_benefit_estimate: Decimal | None = None
    surrender_value: Decimal | None = None
    loan_eligibility: bool | None = None
    loan_amount: Decimal | None = None
    nominee_information: str | None = None
    additional_details: dict[str, Any] = Field(default_factory=dict)


class LifePolicyDetailsRead(LifePolicyDetailsIn):
    policy_id: UUID
    model_config = {"from_attributes": True}


class PolicyMemberCreate(BaseModel):
    person_name: str
    relationship: str = "self"
    linked_person_id: UUID | None = None
    date_of_birth: date | None = None
    member_type: str | None = None
    individual_sum_insured: Decimal | None = None
    coverage_start_date: date | None = None
    coverage_end_date: date | None = None
    notes: str | None = None

    @field_validator("relationship")
    @classmethod
    def check_relationship(cls, v: str) -> str:
        if v not in MEMBER_RELATIONSHIPS:
            raise ValueError(f"relationship must be one of {MEMBER_RELATIONSHIPS}")
        return v


class PolicyMemberRead(PolicyMemberCreate):
    id: UUID
    policy_id: UUID
    model_config = {"from_attributes": True}


class PolicyDataSourceRead(BaseModel):
    id: UUID
    policy_id: UUID
    field_name: str
    source_type: str
    source_reference: str | None = None
    source_timestamp: datetime | None = None
    verified_at: datetime | None = None
    valid_until: datetime | None = None
    confidence_score: Decimal | None = None
    verification_status: str
    extracted_value: str | None = None
    model_config = {"from_attributes": True}


class PolicyVerificationEventRead(BaseModel):
    id: UUID
    policy_id: UUID
    field_name: str
    previous_value: str | None = None
    proposed_value: str | None = None
    accepted_value: str | None = None
    source_type: str
    source_reference: str | None = None
    event_type: str
    detected_at: datetime
    confirmed_at: datetime | None = None
    confirmed_by: str | None = None
    verification_status: str
    model_config = {"from_attributes": True}


class PolicyVerificationCreate(BaseModel):
    field_name: str
    proposed_value: str | None = None
    source_type: str = "manual_entry"
    source_reference: str | None = None
    verification_status: str = "unverified"
    confidence_score: Decimal | None = None
    notes: str | None = None


class InsurancePolicyCreate(BaseModel):
    provider: str
    policy_number: str | None = None
    policy_name: str
    policy_category: str
    policy_type: str
    policy_owner: str
    commencement_date: date | None = None
    expiry_date: date | None = None
    maturity_date: date | None = None
    sum_assured: Decimal | None = None
    premium_amount: Decimal | None = None
    premium_frequency: str = "yearly"
    next_premium_date: date | None = None
    grace_period_days: int | None = None
    policy_status: str = "active"
    currency: str = "INR"
    notes: str | None = None
    health_details: HealthPolicyDetailsIn | None = None
    life_details: LifePolicyDetailsIn | None = None
    members: list[PolicyMemberCreate] = Field(default_factory=list)

    @field_validator("policy_category")
    @classmethod
    def check_category(cls, v: str) -> str:
        if v not in POLICY_CATEGORIES:
            raise ValueError(f"policy_category must be one of {POLICY_CATEGORIES}")
        return v

    @field_validator("premium_frequency")
    @classmethod
    def check_freq(cls, v: str) -> str:
        if v not in PREMIUM_FREQUENCIES:
            raise ValueError(f"premium_frequency must be one of {PREMIUM_FREQUENCIES}")
        return v

    @field_validator("policy_status")
    @classmethod
    def check_status(cls, v: str) -> str:
        if v not in POLICY_STATUSES:
            raise ValueError(f"policy_status must be one of {POLICY_STATUSES}")
        return v

    @field_validator("sum_assured", "premium_amount")
    @classmethod
    def check_non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("monetary amount must be non-negative")
        return v


class InsurancePolicyUpdate(BaseModel):
    provider: str | None = None
    policy_number: str | None = None
    policy_name: str | None = None
    policy_category: str | None = None
    policy_type: str | None = None
    policy_owner: str | None = None
    commencement_date: date | None = None
    expiry_date: date | None = None
    maturity_date: date | None = None
    sum_assured: Decimal | None = None
    premium_amount: Decimal | None = None
    premium_frequency: str | None = None
    next_premium_date: date | None = None
    grace_period_days: int | None = None
    policy_status: str | None = None
    currency: str | None = None
    notes: str | None = None
    health_details: HealthPolicyDetailsIn | None = None
    life_details: LifePolicyDetailsIn | None = None


class InsurancePolicyRead(BaseModel):
    id: UUID
    person_id: UUID
    provider: str
    policy_number_masked: str | None = None
    policy_name: str
    policy_category: str
    policy_type: str
    policy_owner: str
    commencement_date: date | None = None
    expiry_date: date | None = None
    maturity_date: date | None = None
    sum_assured: Decimal | None = None
    premium_amount: Decimal | None = None
    premium_frequency: str
    next_premium_date: date | None = None
    grace_period_days: int | None = None
    policy_status: str
    currency: str
    notes: str | None = None
    verification_status: str = "unverified"
    last_verified_at: datetime | None = None
    last_verified_source: str | None = None
    member_count: int = 0
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}


class InsurancePolicyDetail(InsurancePolicyRead):
    health_details: HealthPolicyDetailsRead | None = None
    life_details: LifePolicyDetailsRead | None = None
    members: list[PolicyMemberRead] = Field(default_factory=list)
    data_sources: list[PolicyDataSourceRead] = Field(default_factory=list)
    verification_events: list[PolicyVerificationEventRead] = Field(default_factory=list)
    consolidated_provenance: list[ConsolidatedFieldProvenance] = Field(default_factory=list)


class InsuranceDashboard(BaseModel):
    total_policies: int
    active_policies: int
    total_health_cover: Decimal
    total_life_cover: Decimal
    annual_premium_commitment: Decimal
    single_premium_total: Decimal
    covered_members_count: int
    verified_policies: int
    review_due_policies: int
    unverified_policies: int
    conflicting_policies: int
    upcoming_premiums: list[InsurancePolicyRead] = Field(default_factory=list)
    upcoming_renewals: list[InsurancePolicyRead] = Field(default_factory=list)


PREMIUM_PAYMENT_STATUSES = (
    "upcoming",
    "due",
    "paid",
    "partially_paid",
    "overdue",
    "waived",
    "cancelled",
    "unknown",
)

DOCUMENT_TYPES = (
    "policy_bond",
    "policy_schedule",
    "premium_receipt",
    "renewal_notice",
    "policy_wording",
    "endorsement",
    "claim_document",
    "medical_report",
    "maturity_notice",
    "surrender_document",
    "other",
)


class PolicyPremiumCreate(BaseModel):
    due_date: date
    expected_amount: Decimal = Field(gt=0)
    actual_amount: Decimal | None = Field(default=None, ge=0)
    paid_date: date | None = None
    payment_status: str = "upcoming"
    payment_method: str | None = None
    transaction_id: UUID | None = None
    receipt_document_id: UUID | None = None
    insurer_reference: str | None = None
    source: str = "manual"

    @field_validator("payment_status")
    @classmethod
    def _valid_status(cls, v: str) -> str:
        if v not in PREMIUM_PAYMENT_STATUSES:
            raise ValueError(f"payment_status must be one of {PREMIUM_PAYMENT_STATUSES}")
        return v


class PolicyPremiumUpdate(BaseModel):
    expected_amount: Decimal | None = Field(default=None, gt=0)
    actual_amount: Decimal | None = Field(default=None, ge=0)
    paid_date: date | None = None
    payment_status: str | None = None
    payment_method: str | None = None
    transaction_id: UUID | None = None
    receipt_document_id: UUID | None = None
    insurer_reference: str | None = None

    @field_validator("payment_status")
    @classmethod
    def _valid_status(cls, v: str | None) -> str | None:
        if v is not None and v not in PREMIUM_PAYMENT_STATUSES:
            raise ValueError(f"payment_status must be one of {PREMIUM_PAYMENT_STATUSES}")
        return v


class PolicyPremiumRead(BaseModel):
    id: UUID
    policy_id: UUID
    due_date: date
    expected_amount: Decimal
    actual_amount: Decimal | None = None
    paid_date: date | None = None
    payment_status: str
    payment_method: str | None = None
    transaction_id: UUID | None = None
    bill_id: UUID | None = None
    receipt_document_id: UUID | None = None
    insurer_reference: str | None = None
    source: str
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}


class PremiumReconcileSuggestion(BaseModel):
    premium_id: UUID
    policy_id: UUID
    policy_name: str
    provider: str
    due_date: date
    expected_amount: Decimal
    transaction_id: UUID
    txn_date: date
    txn_amount: Decimal
    txn_description: str
    confidence: float
    reason: str


class PremiumReconcileResult(BaseModel):
    auto_reconciled: list[PolicyPremiumRead] = Field(default_factory=list)
    suggestions: list[PremiumReconcileSuggestion] = Field(default_factory=list)


class PolicyDocumentRead(BaseModel):
    id: UUID
    policy_id: UUID
    document_type: str
    document_name: str
    content_type: str | None = None
    file_size: int | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    uploaded_at: datetime
    source: str
    verification_status: str
    metadata_: dict[str, Any] = Field(default_factory=dict)
    model_config = {"from_attributes": True}


class VerificationSummary(BaseModel):
    total_policies: int
    verified: int
    recently_updated: int
    review_due: int
    unverified: int
    conflicting_data: int
    expired_information: int
    pending_events: list[PolicyVerificationEventRead] = Field(default_factory=list)


class VerificationDecision(BaseModel):
    accepted_value: str | None = None
    evidence_document_id: UUID | None = None
    notes: str | None = None


class DocumentAttestRequest(BaseModel):
    field_names: list[str] | None = None
    notes: str | None = None


class ConsolidatedFieldProvenance(BaseModel):
    field_name: str
    current_value: str | None = None
    verification_status: str
    confidence_score: Decimal
    source_count: int
    sources: list[PolicyDataSourceRead] = Field(default_factory=list)
