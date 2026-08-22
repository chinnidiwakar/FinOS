"""
Local manual test for the Gmail email ingest pipeline.

Usage:
    python scripts/test_email_ingest.py [--dry-run]

--dry-run : parse and print what would be ingested, but don't write to DB or label emails.

Prerequisites:
    1. make dev-db               (Postgres + Redis running locally)
    2. make migrate              (migration 0006 applied)
    3. GMAIL_* vars in .env      (see scripts/gmail_authorize.py)
    4. make dev-api  (optional — this script connects to DB directly, no API needed)
"""

import asyncio
import os
import sys

# Load .env before importing api modules
from pathlib import Path
env_path = Path(__file__).parent.parent / ".env"
if env_path.exists():
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip())

# ── dry-run mode ──────────────────────────────────────────────────────────────

DRY_RUN = "--dry-run" in sys.argv

async def run_dry() -> None:
    """Show what emails would be parsed without touching DB or Gmail labels."""
    from api.services.gmail_client import build_client_from_settings
    from parsers.email_parser import parse_email_raw

    client = build_client_from_settings()
    if client is None:
        print("ERROR: Gmail credentials not set. Check GMAIL_* in .env")
        sys.exit(1)

    # Use same query as the real poller
    query = (
        "from:(alerts@hdfcbank.bank.in OR alerts@axis.bank.in OR AxisBank.Alerts@axis.bank.in"
        " OR statements@axis.bank.in)"
        " -label:finos/processed"
        " newer_than:3d"
    )
    print(f"Querying Gmail: {query}\n")
    msg_ids = client.list_new(query=query, max_results=20)
    print(f"Found {len(msg_ids)} messages")

    import email as _e
    import email.policy
    from datetime import datetime

    for mid in msg_ids:
        raw = client.get_raw(mid)
        if not raw:
            print(f"  {mid}: COULD NOT FETCH")
            continue
        msg = _e.message_from_bytes(raw, policy=email.policy.default)
        sender  = msg.get("From", "")
        subject = msg.get("Subject", "")
        received_at = datetime.utcnow()

        parsed = parse_email_raw(raw, sender, subject, received_at)
        if parsed is None:
            print(f"  {mid}: SKIPPED (not a txn alert) — {subject[:60]}")
        else:
            print(
                f"  {mid}: WOULD INGEST — {parsed.bank} {parsed.account_kind} "
                f"last4={parsed.account_last4} {parsed.direction} ₹{parsed.amount} "
                f"ref={parsed.txn_ref} date={parsed.txn_date}"
            )


async def run_live() -> None:
    """Run the full ingest job once — writes to local DB and labels Gmail."""
    from api.services.email_ingest import run_email_ingest_job
    print("Running email ingest job (live — will write to DB and label Gmail)...")
    await run_email_ingest_job()
    print("Done.")


if __name__ == "__main__":
    if DRY_RUN:
        asyncio.run(run_dry())
    else:
        asyncio.run(run_live())
