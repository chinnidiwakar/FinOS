from fastapi import APIRouter
from api.routes.v1 import (
    auth, categories, persons, holdings, transactions,
    statements, dashboard, spend, sync, investments, ingest, connections,
    statement_secrets, bills, recurring, reconciliation, connectors, mcp,
    counterparties, insurance, invites, export, budgets, goals, tags, splits, attachments,
    mfa, loans, retirement, web_push, insights, appearance, merchants, imports,
    reports, transfer_matches, statement_vault,
)

router = APIRouter(prefix="/v1")
router.include_router(auth.router,              prefix="/auth",               tags=["auth"])
router.include_router(persons.router,           prefix="/persons",            tags=["persons"])
router.include_router(holdings.router,          prefix="/holdings",           tags=["holdings"])
router.include_router(transactions.router,      prefix="/transactions",       tags=["transactions"])
router.include_router(counterparties.router,    prefix="/counterparties",     tags=["counterparties"])
router.include_router(statements.router,        prefix="/statements",         tags=["statements"])
router.include_router(statement_vault.router,   prefix="/statements/vault",   tags=["statement-vault"])
router.include_router(dashboard.router,         prefix="/dashboard",          tags=["dashboard"])
router.include_router(categories.router,        prefix="/categories",         tags=["categories"])
router.include_router(spend.router,             prefix="/spend",              tags=["spend"])
router.include_router(sync.router,              prefix="/sync",               tags=["sync"])
router.include_router(investments.router,       prefix="/investments",        tags=["investments"])
router.include_router(ingest.router,            prefix="/ingest",             tags=["ingest"])
router.include_router(connections.router,       prefix="/connections",        tags=["connections"])
router.include_router(connectors.router,        prefix="/connectors",         tags=["connectors"])
router.include_router(statement_secrets.router, prefix="/statement-secrets",  tags=["statement-secrets"])
router.include_router(bills.router,             prefix="/bills",              tags=["bills"])
router.include_router(insurance.router,         prefix="/insurance",          tags=["insurance"])
router.include_router(recurring.router,         prefix="/recurring",          tags=["recurring"])
router.include_router(reconciliation.router,    prefix="/reconciliation",     tags=["reconciliation"])
router.include_router(mcp.router,               prefix="/mcp",                tags=["mcp"])
router.include_router(invites.router,           prefix="/invites",            tags=["invites"])
router.include_router(export.router,            prefix="/export",             tags=["export"])
router.include_router(budgets.router,           prefix="/budgets",            tags=["budgets"])
router.include_router(goals.router,             prefix="/goals",              tags=["goals"])
router.include_router(tags.router,              prefix="/tags",               tags=["tags"])
router.include_router(splits.router,            prefix="/transactions",       tags=["splits"])
router.include_router(attachments.router,       prefix="/transactions",       tags=["attachments"])
router.include_router(mfa.router,               prefix="/auth/mfa",           tags=["mfa"])
router.include_router(loans.router,             prefix="/loans",              tags=["loans"])
router.include_router(retirement.router,        prefix="/retirement",         tags=["retirement"])
router.include_router(web_push.router,          prefix="/web-push",           tags=["web-push"])
router.include_router(insights.router,          prefix="/insights",           tags=["insights"])
router.include_router(appearance.router,        prefix="/appearance",         tags=["appearance"])
router.include_router(merchants.router,         prefix="/merchants",          tags=["merchants"])
router.include_router(imports.router,           prefix="/imports",            tags=["imports"])
router.include_router(reports.router,           prefix="/reports",            tags=["reports"])
router.include_router(transfer_matches.router,  prefix="/transfer-matches",   tags=["transfer-matches"])
