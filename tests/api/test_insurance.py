"""Unit and integration tests for Insurance & Policies Phase 1."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.insurance import HealthPolicyDetails, InsurancePolicy, LifePolicyDetails, PolicyDataSource
from api.models.persons import Person
from api.repos import insurance as repo
from api.schemas.insurance import InsurancePolicyCreate, PolicyMemberCreate
from api.services import insurance as service


# ── Pure unit tests (no DB required) ──────────────────────────────────────────

def test_mask_policy_number():
    assert repo.mask_policy_number(None) is None
    assert repo.mask_policy_number("   ") is None
    assert repo.mask_policy_number("1234") == "••••"
    assert repo.mask_policy_number("1234567890") == "••••7890"


def test_annualize_premium_frequencies():
    assert service.annualize_premium(Decimal("1000"), "monthly") == Decimal("12000")
    assert service.annualize_premium(Decimal("3000"), "quarterly") == Decimal("12000")
    assert service.annualize_premium(Decimal("6000"), "half_yearly") == Decimal("12000")
    assert service.annualize_premium(Decimal("12000"), "yearly") == Decimal("12000")
    assert service.annualize_premium(Decimal("50000"), "single") == Decimal("0")
    assert service.annualize_premium(None, "yearly") == Decimal("0")


def test_health_policy_cover_uses_floater_once():
    p = InsurancePolicy(
        person_id=uuid.uuid4(),
        provider="HDFC ERGO",
        policy_name="Optima Secure",
        policy_category="health",
        policy_type="family_floater",
        policy_owner="Self",
        sum_assured=Decimal("1000000"),
    )
    h = HealthPolicyDetails(policy_id=uuid.uuid4(), floater_sum_insured=Decimal("1500000"))
    assert service.health_policy_cover(p, h) == Decimal("1500000")
    assert service.health_policy_cover(p, None) == Decimal("1000000")


def test_life_policy_cover_prefers_basic_sum_assured():
    p = InsurancePolicy(
        person_id=uuid.uuid4(),
        provider="LIC",
        policy_name="Jeevan Anand",
        policy_category="life",
        policy_type="endowment",
        policy_owner="Self",
        sum_assured=Decimal("500000"),
    )
    life = LifePolicyDetails(policy_id=uuid.uuid4(), basic_sum_assured=Decimal("800000"))
    assert service.life_policy_cover(p, life) == Decimal("800000")
    assert service.life_policy_cover(p, None) == Decimal("500000")


def test_derive_policy_verification_summary_states():
    assert service.derive_policy_verification_summary([]) == ("unverified", None, None)

    now = datetime.now(timezone.utc)
    manual = PolicyDataSource(
        policy_id=uuid.uuid4(),
        field_name="premium_amount",
        source_type="manual_entry",
        verification_status="unverified",
    )
    assert service.derive_policy_verification_summary([manual])[0] == "unverified"

    verified = PolicyDataSource(
        policy_id=uuid.uuid4(),
        field_name="premium_amount",
        source_type="insurer_document",
        verified_at=now,
        verification_status="verified",
    )
    assert service.derive_policy_verification_summary([verified]) == ("verified", now, "insurer_document")

    conflict = PolicyDataSource(
        policy_id=uuid.uuid4(),
        field_name="next_premium_date",
        source_type="insurer_email",
        verification_status="conflicting_data",
    )
    assert service.derive_policy_verification_summary([verified, conflict])[0] == "conflicting_data"


# ── DB-backed integration tests ───────────────────────────────────────────────

@pytest_asyncio.fixture
async def two_persons(db_session):
    p1 = Person(id=uuid.uuid4(), name="Owner A")
    p2 = Person(id=uuid.uuid4(), name="Owner B")
    db_session.add_all([p1, p2])
    await db_session.commit()
    return p1, p2


@pytest.mark.asyncio
async def test_policy_lifecycle_provenance_and_isolation(db_session, two_persons):
    p1, p2 = two_persons
    policy = await service.create_policy(
        db_session,
        p1.id,
        InsurancePolicyCreate(
            provider="HDFC ERGO",
            policy_number="POL987654321",
            policy_name="Optima Secure",
            policy_category="health",
            policy_type="family_floater",
            policy_owner="Owner A",
            sum_assured=Decimal("1000000"),
            premium_amount=Decimal("2000"),
            premium_frequency="monthly",
            next_premium_date=date(2027, 1, 15),
            members=[
                PolicyMemberCreate(person_name="Owner A", relationship="self"),
                PolicyMemberCreate(person_name="Spouse A", relationship="spouse"),
            ],
        ),
    )

    assert policy.policy_number_masked == "••••4321"
    detail = await service.to_policy_detail(db_session, policy)
    assert detail.verification_status == "unverified"
    assert len(detail.members) == 2
    assert len(detail.verification_events) >= 1

    # Cross-person isolation
    assert await repo.get_policy(db_session, p2.id, policy.id) is None

    # Dashboard aggregates without double-counting floater
    dash = await service.build_dashboard(db_session, p1.id)
    assert dash.total_health_cover == Decimal("1000000")
    assert dash.annual_premium_commitment == Decimal("24000")
    assert dash.covered_members_count == 2
    assert dash.unverified_policies == 1


def test_advance_due_date_frequencies_and_leap_years():
    from api.services.insurance_premiums import advance_due_date

    assert advance_due_date(date(2026, 1, 15), "monthly") == date(2026, 2, 15)
    assert advance_due_date(date(2026, 1, 15), "quarterly") == date(2026, 4, 15)
    assert advance_due_date(date(2026, 1, 15), "half_yearly") == date(2026, 7, 15)
    assert advance_due_date(date(2026, 1, 15), "yearly") == date(2027, 1, 15)
    assert advance_due_date(date(2026, 1, 15), "single") is None

    # Leap-year Feb 29 clamps to Feb 28 in non-leap years
    assert advance_due_date(date(2024, 2, 29), "yearly") == date(2025, 2, 28)
    # Anchor day preserves 31st across short months
    feb = advance_due_date(date(2026, 1, 31), "monthly", anchor_day=31)
    assert feb == date(2026, 2, 28)
    mar = advance_due_date(feb, "monthly", anchor_day=31)
    assert mar == date(2026, 3, 31)


def test_reconciliation_scoring_rules():
    from uuid import uuid4
    from api.models.insurance import InsurancePolicy, PolicyPremium
    from api.services.insurance_reconciliation import score_premium_transaction_match

    policy = InsurancePolicy(
        id=uuid4(),
        person_id=uuid4(),
        provider="LIC of India",
        policy_name="Jeevan Anand",
        policy_category="life",
        policy_type="endowment",
        policy_owner="Owner",
        premium_frequency="yearly",
        policy_status="active",
        grace_period_days=30,
    )
    premium = PolicyPremium(
        id=uuid4(),
        policy_id=policy.id,
        due_date=date(2026, 11, 15),
        expected_amount=Decimal("12000.00"),
        payment_status="due",
    )

    hit = score_premium_transaction_match(
        policy,
        premium,
        txn_amount=Decimal("-12000.00"),
        txn_date=date(2026, 11, 16),
        txn_description="UPI/LIC OF INDIA PREMIUM",
    )
    assert hit is not None and hit[0] >= 0.90

    # Credits must never match premium payments
    assert (
        score_premium_transaction_match(
            policy,
            premium,
            txn_amount=Decimal("12000.00"),
            txn_date=date(2026, 11, 16),
            txn_description="LIC REFUND",
        )
        is None
    )

    # Exact amount without provider keyword requires manual confirmation (< 0.90)
    ambiguous = score_premium_transaction_match(
        policy,
        premium,
        txn_amount=Decimal("-12000.00"),
        txn_date=date(2026, 11, 16),
        txn_description="NEFT TRANSFER",
    )
    assert ambiguous is not None and ambiguous[0] < 0.90

    # Outside window does not match
    assert (
        score_premium_transaction_match(
            policy,
            premium,
            txn_amount=Decimal("-12000.00"),
            txn_date=date(2026, 8, 1),
            txn_description="LIC PREMIUM",
        )
        is None
    )


def test_document_upload_validation():
    import pytest
    from fastapi import HTTPException
    from api.services.insurance_documents import MAX_DOCUMENT_BYTES, validate_document_upload

    name, ext = validate_document_upload("LIC Policy Bond (2026).pdf", 1024)
    assert ext == ".pdf"
    assert name.endswith(".pdf")

    with pytest.raises(HTTPException) as exc:
        validate_document_upload("malware.exe", 500)
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc2:
        validate_document_upload("empty.pdf", 0)
    assert exc2.value.status_code == 400

    with pytest.raises(HTTPException) as exc3:
        validate_document_upload("huge.pdf", MAX_DOCUMENT_BYTES + 1)
    assert exc3.value.status_code == 413


def test_verification_precedence_and_conflict_detection():
    from datetime import datetime, timezone
    from api.services.insurance_verification import detect_conflict, should_replace_source

    t_old = datetime(2026, 1, 1, tzinfo=timezone.utc)
    t_new = datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert should_replace_source(t_new, t_old) is False
    assert should_replace_source(t_old, t_new) is True
    assert should_replace_source(None, t_old) is True

    assert detect_conflict("12000", "12500") is True
    assert detect_conflict(" Active ", "active") is False
    assert detect_conflict(None, "12000") is False


def test_manual_entry_never_self_verifies_and_consolidation_dedupes():
    from uuid import uuid4
    from api.models.insurance import PolicyDataSource
    from api.services.insurance import consolidate_field_provenance, derive_policy_verification_summary

    pid = uuid4()
    # Even if a legacy manual_entry row has verification_status="verified", it stays unverified
    manual = PolicyDataSource(
        id=uuid4(),
        policy_id=pid,
        field_name="premium_amount",
        source_type="manual_entry",
        verification_status="verified",
        extracted_value="12000",
        metadata_={},
    )
    overall, _, _ = derive_policy_verification_summary([manual])
    assert overall == "unverified"

    # Two sources with the SAME sha256 deduplicate to source_count == 1 (0.750 confidence)
    doc_a = PolicyDataSource(
        id=uuid4(),
        policy_id=pid,
        field_name="premium_amount",
        source_type="official_document",
        source_reference="doc:1",
        verification_status="verified",
        extracted_value="12000",
        metadata_={"sha256": "abc123"},
    )
    email_same_pdf = PolicyDataSource(
        id=uuid4(),
        policy_id=pid,
        field_name="premium_amount",
        source_type="insurer_email",
        source_reference="msg:1",
        verification_status="verified",
        extracted_value="12000",
        metadata_={"sha256": "abc123"},
    )
    c1 = consolidate_field_provenance([manual, doc_a, email_same_pdf])[0]
    assert c1.source_count == 1
    assert c1.confidence_score == Decimal("0.750")
    assert c1.verification_status == "verified"

    # Adding a second distinct authoritative source increases confidence to 0.900
    receipt_b = PolicyDataSource(
        id=uuid4(),
        policy_id=pid,
        field_name="premium_amount",
        source_type="insurer_email",
        source_reference="msg:2",
        verification_status="verified",
        extracted_value="12000",
        metadata_={"sha256": "def456"},
    )
    c2 = consolidate_field_provenance([manual, doc_a, receipt_b])[0]
    assert c2.source_count == 2
    assert c2.confidence_score == Decimal("0.900")

    # Conflicting authoritative values flag conflicting_data
    conflict_src = PolicyDataSource(
        id=uuid4(),
        policy_id=pid,
        field_name="premium_amount",
        source_type="insurer_api",
        source_reference="api:1",
        verification_status="verified",
        extracted_value="13500",
        metadata_={},
    )
    c_conflict = consolidate_field_provenance([doc_a, conflict_src])[0]
    assert c_conflict.verification_status == "conflicting_data"
