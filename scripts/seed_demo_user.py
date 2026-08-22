#!/usr/bin/env python3
"""
One-off / manual entry point for seeding the public demo account (the same
logic the nightly `demo_reset` APScheduler job runs — see
api/services/demo_reset.py for the actual seed data and reset logic).

Usage:
    mise exec -- python scripts/seed_demo_user.py

Requires DATABASE_URL (mise loads it from .env locally).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from api.services.demo_reset import DEMO_EMAIL, DEMO_PASSWORD, reset_demo_account


async def main() -> None:
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        sys.exit("DATABASE_URL not set. Run via: mise exec -- python scripts/seed_demo_user.py")

    engine = create_async_engine(db_url, echo=False)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as session:
        person_id = await reset_demo_account(session)
    await engine.dispose()

    print("✓ Demo account seeded.")
    print(f"  Login:  {DEMO_EMAIL} / {DEMO_PASSWORD}")
    print(f"  Person: {person_id}")


if __name__ == "__main__":
    asyncio.run(main())
