"""Saved CSV import profiles: validation, upsert, list and delete."""

import uuid

import pytest
from fastapi import HTTPException

from api.models.persons import Person
from api.routes.v1.imports import (
    delete_csv_profile,
    list_csv_profiles,
    save_csv_profile,
)
from api.schemas.statement_vault import CsvProfileCreate
from api.services.csv_import import validate_profile_mapping

VALID_MAPPING = {"date": "Date", "description": "Narration", "amount": "Amount"}


def test_validate_profile_mapping_rules():
    validate_profile_mapping(VALID_MAPPING, "DD/MM/YYYY", "signed")
    validate_profile_mapping(
        {"date": "Date", "description": "Narration", "debit": "Withdrawal", "credit": "Deposit"},
        "YYYY-MM-DD",
        "debit_credit",
    )
    with pytest.raises(ValueError):
        validate_profile_mapping(VALID_MAPPING, "BAD", "signed")
    with pytest.raises(ValueError):
        validate_profile_mapping(VALID_MAPPING, "YYYY-MM-DD", "bad")
    with pytest.raises(ValueError):
        validate_profile_mapping({"date": "Date"}, "YYYY-MM-DD", "signed")
    with pytest.raises(ValueError):
        validate_profile_mapping(
            {"date": "Date", "description": "Narration"}, "YYYY-MM-DD", "debit_credit"
        )
    with pytest.raises(ValueError):
        validate_profile_mapping(
            {"date": "Date", "description": "Narration", "amount": "Date"}, "YYYY-MM-DD", "signed"
        )
    with pytest.raises(ValueError):
        validate_profile_mapping({"date": "Date", "description": "N", "unknown": "X"}, "YYYY-MM-DD", "signed")


async def test_csv_profile_upsert_list_delete(db_session):
    person = Person(id=uuid.uuid4(), name="Profile Tester")
    db_session.add(person)
    await db_session.commit()

    saved = await save_csv_profile(
        CsvProfileCreate(
            name="HDFC Savings",
            mapping=VALID_MAPPING,
            date_format="DD/MM/YYYY",
            amount_mode="signed",
        ),
        db_session, person.id,
    )
    assert saved.name == "HDFC Savings"
    assert saved.mapping["date"] == "Date"
    assert saved.date_format == "DD/MM/YYYY"

    listed = await list_csv_profiles(db_session, person.id)
    assert [p.name for p in listed] == ["HDFC Savings"]

    # Same name → updates the mapping instead of duplicating.
    updated = await save_csv_profile(
        CsvProfileCreate(
            name="HDFC Savings",
            mapping={"date": "Txn Date", "description": "Details", "amount": "Amt"},
            date_format="YYYY-MM-DD",
            amount_mode="signed",
        ),
        db_session, person.id,
    )
    assert updated.id == saved.id
    assert updated.mapping["description"] == "Details"
    assert len(await list_csv_profiles(db_session, person.id)) == 1

    with pytest.raises(HTTPException) as exc:
        await save_csv_profile(
            CsvProfileCreate(name="Broken", mapping={"date": "Date"}),
            db_session, person.id,
        )
    assert exc.value.status_code == 422

    await delete_csv_profile(saved.id, db_session, person.id)
    assert await list_csv_profiles(db_session, person.id) == []

    with pytest.raises(HTTPException) as exc:
        await delete_csv_profile(saved.id, db_session, person.id)
    assert exc.value.status_code == 404
