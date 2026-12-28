"""CSV streaming unit checks without full-app/DB fixture imports."""
import csv
import importlib.util
import io
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest


@pytest.fixture
def route():
    spec = importlib.util.spec_from_file_location(
        "transactions_export_test",
        Path(__file__).parents[1] / "api/routes/v1/transactions.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_early", [False, True])
async def test_export_streams_batches_and_closes_resources(route, monkeypatch, stop_early):
    events = []
    txn = SimpleNamespace(
        txn_date=date(2026, 1, 2), description_raw='=SUM(1,2)\n"quoted"',
        category=None, user_category=None, amount=Decimal("-12.50"),
        txn_type=SimpleNamespace(value="standard"), source_row_hash="a" * 64,
    )

    class Result:
        def __init__(self):
            self.batches = None

        def partitions(self, size):
            assert size == 500

            async def batches():
                events.append("first batch")
                yield [(txn, "@Account")] * 500
                events.append("second batch")
                yield [(txn, "@Account")]

            self.batches = batches()
            return self.batches

        async def close(self):
            if self.batches is not None:
                await self.batches.aclose()
            events.append("cursor closed")

    class Session:
        async def __aenter__(self):
            events.append("session opened")
            return self

        async def __aexit__(self, *args):
            events.append("session closed")

        async def stream(self, query):
            assert query.get_execution_options()["yield_per"] == 500
            return Result()

    monkeypatch.setattr(route, "AsyncSessionLocal", Session)
    response = await route.export_csv(
        None, uuid4(), txn_id=None, account_id=None, from_date=None,
        to_date=None, search=None, needs_review=False,
    )
    assert events == []
    iterator = response.body_iterator
    header = await iterator.__anext__()
    first = await iterator.__anext__()
    assert "second batch" not in events
    if stop_early:
        await iterator.aclose()
    else:
        rest = [chunk async for chunk in iterator]
        rows = list(csv.reader(io.StringIO(header + first + "".join(rest))))
        assert len(rows) == 502
        assert rows[1] == [
            "2026-01-02", "'@Account", '\'=SUM(1,2)\n"quoted"',
            "", "", "-12.50", "standard", "a" * 12,
        ]
    assert events[-2:] == ["cursor closed", "session closed"]
    assert response.headers["content-disposition"] == (
        'attachment; filename="finos_transactions_all_all.csv"'
    )
