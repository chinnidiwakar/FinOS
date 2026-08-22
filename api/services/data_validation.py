"""
Nightly wrapper around scripts/validate_data.py's invariant checks.

The checks themselves already exist and are used ad hoc via `make
validate-data` / `make validate-strict`, but nothing ran them automatically —
so a silently-broken invariant (the exact "silent gap" pattern this project
has hit before: blanket transfer rules, an untracked account, a parser
regression) could sit undetected for months. This job runs the same checks
every night and logs any failure loudly instead.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def run_data_validation_job() -> None:
    """APScheduler entry point — run scripts/validate_data.py's checks nightly."""
    from api.core.config import settings
    from scripts.validate_data import run as run_validation

    try:
        result = await run_validation(settings.database_url)
    except Exception:
        logger.exception("data_validation: checks failed to run (non-fatal)")
        return

    for msg in result.errors:
        logger.error("data_validation: FAIL — %s", msg)
    for msg in result.warnings:
        logger.warning("data_validation: WARN — %s", msg)

    logger.info(
        "data_validation: %d passed, %d failed, %d warnings",
        len(result.passed), len(result.errors), len(result.warnings),
    )
