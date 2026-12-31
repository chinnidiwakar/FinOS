import logging
from contextlib import asynccontextmanager

from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from api.core.config import settings
from api.core.rate_limit import limiter
from api.core.redis import close_redis
from api.core.scheduler import get_scheduler, locked, shutdown_scheduler, start_scheduler
from api.routes.v1 import router as v1_router
from api.services.categorization import run_categorization_job
from api.services.email_ingest import run_email_ingest_job
from api.services.ingestion import run_ingestion_job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)

# Rate limiter is defined once in api/core/rate_limit.py and shared by
# main/auth/mfa so every worker uses the same Redis-backed storage + key func.


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = get_scheduler()
    # All jobs are wrapped in a Redis lock so they run on only one worker per
    # tick (uvicorn runs multiple workers, each with its own scheduler).
    scheduler.add_job(
        locked("ingestion_queue", run_ingestion_job, ttl=25),
        trigger=IntervalTrigger(seconds=30),
        id="ingestion_queue",
        replace_existing=True,
    )
    from apscheduler.triggers.cron import CronTrigger
    # Every CronTrigger below pins timezone="UTC" explicitly — the hour/minute
    # values in the comments are already computed as UTC equivalents of IST
    # times, so this doesn't change behavior; it just stops relying on the
    # container's local tz (which happens to be UTC today but isn't guaranteed
    # by anything if the base image ever changes).
    # Public demo account (landing page): wipe + reseed nightly so visitor
    # edits/deletes self-heal. Runs before nightly_categorization so a fresh
    # demo session is clean before the rest of the nightly pipeline runs.
    from api.services.demo_reset import run_demo_reset_job
    scheduler.add_job(
        locked("demo_reset", run_demo_reset_job, ttl=600),
        trigger=CronTrigger(hour=1, minute=30, timezone="UTC"),
        id="demo_reset",
        replace_existing=True,
    )
    # Mines each person's user_category corrections into personal
    # category_rules (learned or suggested) — runs before nightly_categorization
    # so a rule learned tonight already applies to tonight's categorization pass.
    from api.services.rule_learning import run_rule_learning_job
    scheduler.add_job(
        locked("rule_learning", run_rule_learning_job, ttl=600),
        trigger=CronTrigger(hour=1, minute=45, timezone="UTC"),
        id="rule_learning",
        replace_existing=True,
    )
    scheduler.add_job(
        locked("nightly_categorization", run_categorization_job, ttl=3600),
        trigger=CronTrigger(hour=2, minute=0, timezone="UTC"),
        id="nightly_categorization",
        replace_existing=True,
    )
    # Data integrity invariant checks (scripts/validate_data.py) — previously
    # only ever run ad hoc via `make validate-data`. Runs after categorization
    # so a night's fresh rows are covered; failures/warnings just get logged,
    # this never blocks or mutates anything.
    from api.services.data_validation import run_data_validation_job
    scheduler.add_job(
        locked("data_validation", run_data_validation_job, ttl=600),
        trigger=CronTrigger(hour=2, minute=15, timezone="UTC"),
        id="data_validation",
        replace_existing=True,
    )
    # Per-profile google connections drive ingestion; the job no-ops when none exist.
    scheduler.add_job(
        locked("gmail_ingest", run_email_ingest_job, ttl=280),
        trigger=IntervalTrigger(minutes=5),
        id="gmail_ingest",
        replace_existing=True,
    )
    # Recurring detection: persist series + LLM-adjudicate uncertain candidates.
    # Runs before the bills job so freshly-confirmed series can materialize.
    from api.services.recurring_sync import run_recurring_sync_job
    scheduler.add_job(
        locked("recurring_sync", run_recurring_sync_job, ttl=1800),
        trigger=CronTrigger(hour=2, minute=30, timezone="UTC"),
        id="recurring_sync",
        replace_existing=True,
    )
    # Bills reminder engine: materialize recurring → bills + reconcile paid bills.
    from api.services.bills import run_bills_job
    scheduler.add_job(
        locked("bills_reminders", run_bills_job, ttl=600),
        trigger=CronTrigger(hour=3, minute=0, timezone="UTC"),
        id="bills_reminders",
        replace_existing=True,
    )
    # Insurance premiums: generate upcoming occurrences + reconcile payments.
    from api.services.insurance_premiums import run_insurance_premiums_job
    scheduler.add_job(
        locked("insurance_premiums", run_insurance_premiums_job, ttl=600),
        trigger=CronTrigger(hour=3, minute=5, timezone="UTC"),
        id="insurance_premiums",
        replace_existing=True,
    )
    # Auto-price gold holdings (quantity_grams set) from spot + forex rates.
    from api.services.gold_price import run_gold_price_job
    scheduler.add_job(
        locked("gold_price", run_gold_price_job, ttl=600),
        trigger=CronTrigger(hour=2, minute=45, timezone="UTC"),
        id="gold_price",
        replace_existing=True,
    )
    # IndMoney US-stock holdings sync — calls IndMoney's MCP server directly
    # via OAuth (no Claude/LLM involved); iterates active indmoney connections.
    from api.services.indmoney_networth_sync import run_indmoney_networth_job
    scheduler.add_job(
        locked("indmoney_networth", run_indmoney_networth_job, ttl=300),
        trigger=CronTrigger(hour=3, minute=10, timezone="UTC"),
        id="indmoney_networth",
        replace_existing=True,
    )
    # Groww equity sync — daily after NSE/BSE close (16:05 IST = 10:35 UTC).
    from api.services.connector_jobs import run_groww_sync_job, run_mfcentral_sync_job, run_zerodha_sync_job
    scheduler.add_job(
        locked("groww_sync", run_groww_sync_job, ttl=300),
        trigger=CronTrigger(hour=10, minute=35, timezone="UTC"),
        id="groww_sync",
        replace_existing=True,
    )
    # Zerodha equity + Coin MF sync — daily after NSE/BSE close (16:10 IST = 10:40 UTC).
    scheduler.add_job(
        locked("zerodha_sync", run_zerodha_sync_job, ttl=300),
        trigger=CronTrigger(hour=10, minute=40, timezone="UTC"),
        id="zerodha_sync",
        replace_existing=True,
    )
    # MFCentral full MF position sync — daily at 07:00 IST (01:30 UTC).
    # Signs in and reads the live portfolio JSON the SPA itself loads from
    # (services.mfcentral.com/user/getportfolio) — no PDF, no async wait,
    # ISIN included per scheme. The *only* mutual fund sync path as of
    # 2026-08-07 — the CAMS CAS email/manual-upload ingestion and the AMFI
    # NAV repricing job were both retired after a stale forwarded CAMS email
    # silently overwrote current holdings via a staleness-guard-free path.
    # See CLAUDE.md 2026-08-07.
    scheduler.add_job(
        locked("mfcentral_sync", run_mfcentral_sync_job, ttl=300),
        trigger=CronTrigger(hour=1, minute=30, timezone="UTC"),
        id="mfcentral_sync",
        replace_existing=True,
    )
    # NPS daily NAV repricing via npsnav.in (22:00 IST = 16:30 UTC).
    from api.services.nps_nav import run_nps_nav_job
    scheduler.add_job(
        locked("nps_nav_sync", run_nps_nav_job, ttl=300),
        trigger=CronTrigger(hour=16, minute=30, timezone="UTC"),
        id="nps_nav_sync",
        replace_existing=True,
    )
    from api.services.fx import run_fx_refresh_job
    scheduler.add_job(
        locked("fx_refresh", run_fx_refresh_job, ttl=300),
        trigger=CronTrigger(hour=2, minute=50, timezone="UTC"),
        id="fx_refresh",
        replace_existing=True,
    )
    from api.services.manual_prices import run_manual_price_job
    scheduler.add_job(
        locked("manual_prices", run_manual_price_job, ttl=600),
        trigger=CronTrigger(hour=16, minute=45, timezone="UTC"),
        id="manual_prices",
        replace_existing=True,
    )
    from api.services.insights import run_insights_job
    scheduler.add_job(
        locked("insights", run_insights_job, ttl=600),
        trigger=CronTrigger(hour=3, minute=20, timezone="UTC"),
        id="insights",
        replace_existing=True,
    )
    start_scheduler()
    yield
    shutdown_scheduler()
    await close_redis()


app = FastAPI(
    title="FinOS API",
    version="0.1.0",
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
    lifespan=lifespan,
)

# Attach limiter to app state so slowapi can use it
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# CORS — dynamically includes PUBLIC_BASE_URL and any extra CORS_ORIGINS
_cors_origins = [
    "http://127.0.0.1:3000",
    "http://localhost:3000",
]
if settings.public_base_url:
    _cors_origins.append(settings.public_base_url)
if settings.cors_origins:
    _cors_origins.extend(
        o.strip().rstrip("/") for o in settings.cors_origins.split(",") if o.strip()
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(_cors_origins)),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(v1_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
