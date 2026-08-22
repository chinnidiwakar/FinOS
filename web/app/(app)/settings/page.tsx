import { headers } from "next/headers";
import { getServerApi, getServerMe } from "@/lib/api/server";
import { AccountCard } from "./account-card";
import { UsersCard } from "./users-card";
import { SmsWebhookCard } from "./sms-webhook-card";
import { SmsSendersCard } from "./sms-senders-card";
import { StatementUnlockCard } from "./statement-unlock-card";
import { McpAccessCard } from "./mcp-access-card";
import { McpConnectedAppsCard } from "./mcp-connected-apps-card";
import type { McpOAuthGrant, SmsSenderRule } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const me        = await getServerMe();
  const serverApi = await getServerApi();

  let smsToken: string | null = null;
  try {
    smsToken = (await serverApi.ingest.smsToken()).token;
  } catch { /* API offline */ }

  let mcpToken: string | null = null;
  try {
    mcpToken = (await serverApi.mcp.token()).token;
  } catch { /* API offline */ }

  let mcpGrants: McpOAuthGrant[] = [];
  try {
    mcpGrants = await serverApi.mcp.grants();
  } catch { /* API offline */ }

  let smsSenderRules: SmsSenderRule[] = [];
  try {
    smsSenderRules = await serverApi.ingest.smsSenders.list();
  } catch { /* API offline */ }
  // Reflects wherever this page is actually being served from (localhost:3000
  // in dev, https://finos.arunsharma.me in prod) — the same "/api" prefix
  // Next.js already rewrites to the API for every other request, so it works
  // for a laptop-local MCP server *and* one running on the VPS unchanged.
  const hdrs = await headers();
  const host = hdrs.get("host") ?? "localhost:3000";
  const proto = hdrs.get("x-forwarded-proto") ?? (host.startsWith("localhost") ? "http" : "https");
  const apiBaseUrl = `${proto}://${host}/api`;

  const isAdmin = me?.role === "admin";
  let allPersons: { id: string; name: string; email: string | null; role: string; is_active: boolean }[] = [];
  if (isAdmin) {
    try { allPersons = await serverApi.persons.list() as typeof allPersons; } catch { /* offline */ }
  }

  // Statement unlock data — any holding type with a statement password
  // (credit cards, but also savings/current accounts: HDFC's combined
  // statement needs a per-holding Customer-ID override, set via SQL until
  // this filter included savings accounts too).
  let dobSet = false;
  let statementHoldings: { id: string; nickname: string; institution: string | null; overrideStatus: { name_on_card_set: boolean; password_set: boolean } }[] = [];
  try {
    const [secretsStatus, holdingsRaw] = await Promise.all([
      serverApi.statementSecrets.status(),
      serverApi.holdings.list(true),  // accounts only
    ]);
    dobSet = secretsStatus.dob_set;

    const unlockableHoldings = (holdingsRaw as { id: string; holding_type: string; nickname: string; institution: string | null }[])
      .filter(h => ["credit_card", "savings_account", "current_account"].includes(h.holding_type));

    statementHoldings = await Promise.all(
      unlockableHoldings.map(async h => {
        let overrideStatus = { name_on_card_set: false, password_set: false };
        try { overrideStatus = await serverApi.statementSecrets.holdingStatus(h.id); } catch { /* ok */ }
        return { id: h.id, nickname: h.nickname, institution: h.institution, overrideStatus };
      })
    );
  } catch { /* API offline */ }

  return (
    <div className="max-w-2xl space-y-6">
      <h1 className="font-display text-xl font-semibold tracking-tight">Settings</h1>

      {/* Account card */}
      {me && <AccountCard name={me.name} email={me.email ?? null} />}

      {/* Admin: Users */}
      {isAdmin && me && (
        <UsersCard persons={allPersons} currentUserId={me.id} />
      )}

      {/* SMS Webhook — per-user ingest token */}
      {smsToken && <SmsWebhookCard initialToken={smsToken} endpoint="/api/v1/ingest/sms" />}

      {/* SMS Senders — backend-configurable forwarding allowlist */}
      {smsToken && <SmsSendersCard initialRules={smsSenderRules} />}

      {/* MCP Access — lets an MCP client (Claude Code etc.) read this person's data */}
      {mcpToken && <McpAccessCard initialToken={mcpToken} apiBaseUrl={apiBaseUrl} />}

      {/* Connected Apps — remote OAuth connectors (claude.ai), Phase 1 of docs/ctx/mcp.md */}
      <McpConnectedAppsCard initialGrants={mcpGrants} />

      {/* Statement unlock — DOB + per-account overrides */}
      <StatementUnlockCard dobSet={dobSet} statementHoldings={statementHoldings} />
    </div>
  );
}
