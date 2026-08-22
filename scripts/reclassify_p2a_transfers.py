"""
One-off backfill: undo the "UPI/P2A/" / "IMPS/P2A/" blanket Transfer rules.

Those two category_rules tagged ANY UPI/IMPS person-to-account payment as
category="Transfer" (excluded from spend analytics) regardless of who the
recipient was. A payment to your own other account is correctly a Transfer;
a payment to someone else (rent, a loan repayment, a gift) is real spend and
must not be hidden from /spend. See CLAUDE.md's 2026-06-24 entry.

This script:
  1. Deactivates the two blanket rules in category_rules (kept, not deleted,
     for audit trail — seed_categories.py no longer seeds them on fresh DBs).
  2. Resets category=NULL, txn_type=standard on every transaction whose
     *auto* category is "Transfer" and which has no user_category override.
  3. ALSO clears user_category on rows where the user previously confirmed
     "Transfer" (e.g. via the old confirm-all flow) while the blanket rule was
     live — but ONLY if no remaining active rule actually matches the
     description, i.e. it was never a genuine self-transfer to begin with.
     This is the one case where touching user_category is correct: those
     confirmations encoded the bug, not a real decision (user-approved
     explicitly — see CLAUDE.md's 2026-06-24 entry).
  4. Re-runs the existing rule engine + LLM categorizer for every affected
     person, so genuine self-transfers (still matched by the untouched
     name-anchored self rules) flow straight back to Transfer, and everything
     else gets a real spend category via the now name-aware LLM prompt.

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/reclassify_p2a_transfers.py
  # add --dry-run to preview without writing
"""

import asyncio
import os
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)

sys.path.insert(0, ".")
from api.models.transactions import Transaction, CategoryRule, TxnType  # noqa: E402
from api.services.categorization import _matches  # noqa: E402

_BLANKET_PATTERNS = {"upi/p2a/", "imps/p2a/"}


async def run(dry_run: bool) -> None:
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        # 1. Deactivate the blanket rules.
        rules = list((await session.execute(select(CategoryRule)))
                      .scalars())
        bad_rules = [r for r in rules if r.is_active and r.pattern.lower() in _BLANKET_PATTERNS]
        for r in bad_rules:
            print(f"Deactivating rule: {r.pattern!r} ({r.pattern_type}) -> {r.category}")
            r.is_active = False

        remaining_self_rules = [
            r for r in rules if r.is_active and r.category == "Transfer" and r not in bad_rules
        ]

        def _is_genuine_self(txn: Transaction) -> bool:
            target = txn.merchant_clean or txn.description_raw
            return any(_matches(r, target) for r in remaining_self_rules)

        # 2. Reset auto-category on transactions tagged Transfer (never touch
        #    user_category unless it's specifically the bug-propagated "Transfer").
        txns = list((await session.execute(
            select(Transaction)
            .where(Transaction.txn_type == TxnType.transfer)
            .where((Transaction.category == "Transfer") | (Transaction.user_category == "Transfer"))
        )).scalars())

        person_ids = set()
        reset_count = 0
        unlocked_count = 0
        for t in txns:
            if _is_genuine_self(t):
                continue  # confirmed self-transfer by a real rule — leave as-is
            changed = False
            if t.category == "Transfer":
                t.category = None
                t.subcategory = None
                changed = True
            if t.user_category == "Transfer":
                print(f"  unlock [{t.txn_date}] {t.description_raw[:60]}")
                t.user_category = None
                unlocked_count += 1
                changed = True
            if changed:
                t.txn_type = TxnType.standard
                reset_count += 1
                person_ids.add(t.person_id)

        print(f"\n{len(bad_rules)} rule(s) deactivated, {reset_count} transaction(s) reset "
              f"({unlocked_count} had a user_category override cleared) "
              f"across {len(person_ids)} person(s)")

        if dry_run:
            print("Dry run — nothing written.")
            return

        await session.commit()
        print("Committed reset.")

        # 3. Re-run categorization so the corrected rules/LLM re-classify.
        from api.services.categorization import run_categorization
        for pid in person_ids:
            result = await run_categorization(session, pid, use_llm=True)
            print(f"  re-categorized person {pid}: {result}")


if __name__ == "__main__":
    asyncio.run(run(dry_run="--dry-run" in sys.argv))
