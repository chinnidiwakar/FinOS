"""Unit coverage for bug-sweep fixes that do not need a database."""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx

from api.models.insurance import PolicyDataSource
from api.routes.v1.statements import _bank_key_for_holding
from api.services.email_ingest import _metadata_last4
from api.services.insurance import consolidate_field_provenance
from api.services.mfcentral_token import fetch_via_token
from api.services.statement_password import candidate_passwords


def _source(
    *,
    field_name: str,
    value: str,
    source_type: str,
    timestamp: datetime,
    verification_status: str = "unverified",
):
    return PolicyDataSource(
        id=uuid4(),
        policy_id=uuid4(),
        field_name=field_name,
        source_type=source_type,
        source_reference="ref",
        source_timestamp=timestamp,
        verification_status=verification_status,
        extracted_value=value,
        metadata_={},
    )


def test_statement_bank_key_recognises_yes_bank():
    assert _bank_key_for_holding(SimpleNamespace(institution="YES Bank")) == "yes"


def test_metadata_last4_falls_back_to_account_number():
    assert _metadata_last4({"account_number": "001122334455"}) == "4455"
    assert _metadata_last4({"last4": "9876", "account_number": "001122334455"}) == "9876"
    assert _metadata_last4({}) == ""


def test_yes_bank_candidate_passwords_work_without_name():
    passwords = candidate_passwords("yes", "", date(1990, 6, 18), None, None)
    assert "18061990" in passwords
    assert "1806" in passwords


def test_insurance_provenance_picks_newest_source_regardless_of_input_order():
    older = datetime(2025, 1, 1, tzinfo=timezone.utc)
    newer = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Repo returns newest-first; consolidation must not assume oldest-first.
    sources = [
        _source(field_name="sum_assured", value="2000000", source_type="manual_entry", timestamp=newer),
        _source(field_name="sum_assured", value="1000000", source_type="manual_entry", timestamp=older),
    ]
    result = consolidate_field_provenance(sources)
    assert result[0].current_value == "2000000"


def test_mfcentral_fetch_classifies_transient_vs_rejected_and_accepts_empty(monkeypatch):
    real_client = httpx.AsyncClient

    def _client_for(response: httpx.Response):
        transport = httpx.MockTransport(lambda request: response)
        return lambda *a, **kw: real_client(*a, transport=transport, **kw)

    async def _run(response: httpx.Response):
        monkeypatch.setattr(httpx, "AsyncClient", _client_for(response))
        return await fetch_via_token("PANXYZ789K", "+919999999999", "tok", "req")

    import asyncio

    rejected = asyncio.run(_run(httpx.Response(401, json={"message": "expired"})))
    assert rejected["ok"] is False
    assert rejected.get("transient") is False

    transient = asyncio.run(_run(httpx.Response(503)))
    assert transient["ok"] is False
    assert transient.get("transient") is True

    empty = asyncio.run(_run(httpx.Response(200, json={"data": []})))
    assert empty["ok"] is True
    assert empty["data"]["data"] == []
