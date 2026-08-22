"""
sync_connection() must process a poll batch oldest-first. Gmail's
messages.list returns newest-first, and a bill reminder + its payment
confirmation can land in the same 5-minute poll window (user pays right
after being reminded) — _process_bill_notification only settles a bill
that already exists, so processing the confirmation before the reminder
permanently skips it with no automatic retry. Found on a real DHBVN
electricity payment: the confirmation was logged "skipped", the reminder
landed 5 seconds later in the same batch, and only a manual reconcile
8 minutes on caught it.
"""

import uuid

import pytest

from api.services import email_ingest

pytestmark = pytest.mark.asyncio


class _FakeConnection:
    def __init__(self, person_id):
        self.person_id = person_id


class _FakeGmailClient:
    def __init__(self, newest_first):
        self._newest_first = newest_first

    async def list_new(self, query="", max_results=100):
        return self._newest_first


async def test_sync_connection_processes_oldest_first(monkeypatch):
    person_id = uuid.uuid4()
    # Gmail returns newest-first: "confirmation" would arrive before its
    # own "reminder" in the same batch.
    newest_first = ["confirmation", "reminder", "unrelated"]

    monkeypatch.setattr(
        email_ingest,
        "build_client_for_connection",
        lambda connection: _FakeGmailClient(newest_first),
    )

    processed_order = []

    async def fake_process_message(db, client, mid, pid):
        processed_order.append(mid)
        return "inserted"

    monkeypatch.setattr(email_ingest, "process_message", fake_process_message)

    counts = await email_ingest.sync_connection(None, _FakeConnection(person_id))

    assert processed_order == ["unrelated", "reminder", "confirmation"]
    assert counts == {"inserted": 3}
