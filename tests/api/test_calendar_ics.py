"""Tokenised ICS bill calendar feed: ICS builder + feed token lifecycle."""

import uuid

import pytest
from fastapi import HTTPException

from api.models.persons import Person
from api.routes.v1.calendar import (
    bills_ics,
    create_or_rotate_calendar_feed,
    get_calendar_feed,
    revoke_calendar_feed,
)
from api.services.calendar_ics import build_ics, ics_escape


def test_ics_escape_and_build():
    assert ics_escape("A,B;C\\D\nE") == "A\\,B\\;C\\\\D\\nE"
    ics = build_ics(
        [
            {
                "date": "2027-02-15",
                "type": "bill",
                "bill_id": "b1",
                "title": "Airtel, Fiber; Bill",
                "status": "due_soon",
                "installment_total": 12,
                "installment_no": 3,
            },
            {"date": "2027-02-01", "type": "paycheck", "paycheck_id": "p1", "title": "Salary", "status": "planned"},
        ]
    )
    assert ics.endswith("\r\n")
    assert "\r\n" in ics
    assert "BEGIN:VCALENDAR" in ics and "END:VCALENDAR" in ics
    assert "DTSTART;VALUE=DATE:20270215" in ics
    assert "DTEND;VALUE=DATE:20270216" in ics
    assert "SUMMARY:Airtel\\, Fiber\\; Bill" in ics
    assert "installment 3/12" in ics
    assert "UID:bill-b1-20270215@finsure" in ics
    assert "UID:paycheck-p1-20270201@finsure" in ics
    # Unknown key not present on every event is tolerated.
    assert ics.count("BEGIN:VEVENT") == 2


async def test_feed_token_lifecycle_and_public_ics(db_session):
    person = Person(id=uuid.uuid4(), name="Calendar Tester")
    db_session.add(person)
    await db_session.commit()

    initial = await get_calendar_feed(db_session, person.id)
    assert initial.token is None and initial.url is None

    created = await create_or_rotate_calendar_feed(db_session, person.id)
    assert created.token
    assert created.url and created.url.endswith(f"/api/v1/calendar/bills.ics?token={created.token}")

    current = await get_calendar_feed(db_session, person.id)
    assert current.token == created.token

    response = await bills_ics(db_session, created.token)
    assert response.media_type.startswith("text/calendar")
    body = response.body.decode()
    assert "BEGIN:VCALENDAR" in body

    # Unknown token → 404.
    with pytest.raises(HTTPException) as exc:
        await bills_ics(db_session, "not-a-real-token")
    assert exc.value.status_code == 404

    # Rotating invalidates the old token.
    rotated = await create_or_rotate_calendar_feed(db_session, person.id)
    assert rotated.token and rotated.token != created.token
    with pytest.raises(HTTPException):
        await bills_ics(db_session, created.token)
    await bills_ics(db_session, rotated.token)

    revoked = await revoke_calendar_feed(db_session, person.id)
    assert revoked == {"ok": True}
    after = await get_calendar_feed(db_session, person.id)
    assert after.token is None
    with pytest.raises(HTTPException):
        await bills_ics(db_session, rotated.token)
