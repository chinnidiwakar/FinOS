import Link from "next/link";
import { getServerApi } from "@/lib/api/server";
import type { Bill } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { SpendChart } from "@/components/spend-chart";
import { OnboardingChecklist } from "@/components/onboarding-checklist";
import { ApiOfflineNotice } from "@/components/api-offline-notice";
import { formatINR, formatINRSigned, formatDate, formatRelativeTime } from "@/lib/utils";
import { TrendingDown, Wallet, ArrowLeftRight, CalendarClock, AlertTriangle, PiggyBank } from "lucide-react";

interface ConnectionIssue {
  label: string;
  message: string;
}

export const dynamic = "force-dynamic";

// A positive cc_payment is a credit card's balance going down, not money
// landing in a bank account — green "income" styling would be misleading.
function amountColorClass(amt: number, txnType: string) {
  if (amt < 0) return "text-destructive";
  if (amt === 0 || txnType === "cc_payment") return "text-muted-foreground";
  return "text-green-600";
}

export default async function DashboardPage() {
  let summary;
  const api = await getServerApi();
  let bills: Bill[] = [];
  let gmailConnected = false;
  const connectionIssues: ConnectionIssue[] = [];
  try {
    summary = await api.dashboard.summary();
    bills = await api.bills.list().catch(() => []);

    const [connsRes, mfcentralStatus] = await Promise.all([
      api.connections.list().catch(() => ({ providers: [] })),
      api.connectors.mfcentralStatus().catch(() => null),
    ]);
    gmailConnected = connsRes.providers.some((p) => p.key === "google" && p.connections.length > 0);

    for (const p of connsRes.providers) {
      for (const c of p.connections) {
        if (c.status === "error") {
          connectionIssues.push({ label: p.display_name, message: c.last_error ?? "Needs to be reconnected." });
        }
      }
    }
    if (mfcentralStatus?.configured && !mfcentralStatus.token_connected) {
      connectionIssues.push({ label: "MFCentral", message: "Session expired — reconnect via the mobile app." });
    }
  } catch {
    return <ApiOfflineNotice />;
  }

  const isNewUser = summary.accounts.length === 0 && summary.total_transactions === 0;

  // monthly_spend only contains months with rows — on the 1st/2nd of a month
  // before any ingest lands, .at(-1) would be *last* month, not this one, and
  // "This Month" would silently show the wrong period. Only trust it when its
  // label actually matches today's YYYY-MM.
  const now = new Date();
  const currentMonthLabel = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const latest = summary.monthly_spend.at(-1);
  const thisMonthSpend = latest && latest.month === currentMonthLabel ? latest : undefined;
  const prevMonthSpend = thisMonthSpend ? summary.monthly_spend.at(-2) : undefined;
  const prevTotal = prevMonthSpend ? parseFloat(prevMonthSpend.total) : 0;
  const spendChange =
    thisMonthSpend && prevMonthSpend && prevTotal > 0
      ? ((parseFloat(thisMonthSpend.total) - prevTotal) / prevTotal) * 100
      : null;
  const thisMonthIncome = thisMonthSpend ? parseFloat(thisMonthSpend.income) : 0;
  const thisMonthSaved  = thisMonthSpend ? thisMonthIncome - parseFloat(thisMonthSpend.total) : 0;

  const assets      = summary.accounts.filter((a) => a.is_asset);
  const liabilities = summary.accounts.filter((a) => !a.is_asset);

  // "Your money" net worth: gross holding valuations minus money held for others,
  // plus money owed to you. Falls back to gross when the field is absent.
  const grossNetWorth = parseFloat(summary.net_worth);
  const ownNetWorth   = parseFloat(summary.net_worth_own ?? summary.net_worth);
  const counterpartyPayable    = parseFloat(summary.counterparty_payable ?? "0");
  const counterpartyReceivable = parseFloat(summary.counterparty_receivable ?? "0");

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight">Dashboard</h1>
        <p className="text-muted-foreground text-sm">Overview of your finances</p>
      </div>

      {connectionIssues.length > 0 && (
        <Link
          href="/connections"
          className="flex items-start gap-2 rounded-md border border-amber-600/30 bg-amber-600/10 px-3 py-2 text-sm text-amber-700 hover:bg-amber-600/15 transition-colors"
        >
          <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
          <div>
            <p className="font-medium">
              {connectionIssues.length === 1 ? "A connection needs attention" : `${connectionIssues.length} connections need attention`}
            </p>
            <p className="text-xs mt-0.5 text-amber-700/90">
              {connectionIssues.map((i) => `${i.label}: ${i.message}`).join(" · ")}
            </p>
          </div>
        </Link>
      )}

      {isNewUser && <OnboardingChecklist gmailConnected={gmailConnected} />}

      {/* KPI cards */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Link href="/net-worth">
          <Card className="hover:shadow-md transition-shadow">
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">Net Worth</CardTitle>
              <PiggyBank className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <p className="text-2xl font-bold">{formatINRSigned(ownNetWorth)}</p>
              <p className="text-xs text-muted-foreground mt-1">
                {ownNetWorth !== grossNetWorth || counterpartyPayable !== 0 || counterpartyReceivable !== 0 ? (
                  <>
                    Gross {formatINRSigned(grossNetWorth)}
                    {counterpartyPayable !== 0 && ` · −${formatINR(counterpartyPayable)} held for others`}
                    {counterpartyReceivable !== 0 && ` · +${formatINR(counterpartyReceivable)} owed to you`}
                  </>
                ) : (
                  <>Full breakdown →{summary.net_worth_synced_at && ` · updated ${formatRelativeTime(summary.net_worth_synced_at)}`}</>
                )}
              </p>
            </CardContent>
          </Card>
        </Link>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">This Month</CardTitle>
            <TrendingDown className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">
              {thisMonthSpend ? formatINR(parseFloat(thisMonthSpend.total)) : "—"}
            </p>
            {spendChange !== null && (
              <p className={`text-xs mt-1 ${spendChange > 0 ? "text-destructive" : "text-green-600"}`}>
                {spendChange > 0 ? "+" : ""}{spendChange.toFixed(1)}% vs last month
              </p>
            )}
            {thisMonthSpend && thisMonthIncome > 0 && (
              <p className="text-xs mt-1 text-muted-foreground">
                In {formatINR(thisMonthIncome)} ·{" "}
                <span className={thisMonthSaved >= 0 ? "text-green-600" : "text-destructive"}>
                  {thisMonthSaved >= 0 ? "saved" : "overspent"} {formatINR(Math.abs(thisMonthSaved))}
                </span>
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Accounts</CardTitle>
            <Wallet className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{summary.accounts.length}</p>
            <p className="text-xs text-muted-foreground mt-1">
              {assets.length} savings · {liabilities.length} cards
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Transactions</CardTitle>
            <ArrowLeftRight className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{summary.total_transactions.toLocaleString("en-IN")}</p>
            <p className="text-xs text-muted-foreground mt-1">Total imported</p>
          </CardContent>
        </Card>
      </div>

      {/* Upcoming & overdue bills */}
      {bills.some((b) => b.display_status !== "paid" && b.display_status !== "dismissed") && (() => {
        const open = bills.filter((b) => b.display_status !== "paid" && b.display_status !== "dismissed");
        const sorted = [...open].sort((a, b) => a.days_until_due - b.days_until_due).slice(0, 6);
        const lastChecked = open.reduce<string | null>(
          (latest, b) => (!latest || b.updated_at > latest ? b.updated_at : latest), null
        );
        return (
          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <div>
                <CardTitle className="text-base flex items-center gap-2">
                  <CalendarClock className="h-4 w-4" /> Upcoming &amp; Overdue
                </CardTitle>
                {lastChecked && (
                  <p className="text-[11px] text-muted-foreground mt-0.5">Checked {formatRelativeTime(lastChecked)}</p>
                )}
              </div>
              <Link href="/bills" className="text-xs text-primary hover:underline">View all →</Link>
            </CardHeader>
            <CardContent className="p-0">
              {sorted.map((b) => {
                const overdue  = b.display_status === "overdue";
                const dueSoon  = b.display_status === "due_soon";
                const when = b.days_until_due < 0
                  ? `${Math.abs(b.days_until_due)}d overdue`
                  : b.days_until_due === 0 ? "due today"
                  : b.days_until_due === 1 ? "due tomorrow"
                  : `in ${b.days_until_due}d`;
                return (
                  <div key={b.id} className="flex items-center justify-between px-6 py-3 border-b last:border-0 hover:bg-muted/20">
                    <div className="flex items-center gap-3 min-w-0">
                      {overdue && <AlertTriangle className="h-4 w-4 text-destructive shrink-0" />}
                      <div className="min-w-0">
                        <p className="text-sm font-medium truncate">{b.biller}</p>
                        <p className={`text-xs ${overdue ? "text-destructive" : dueSoon ? "text-amber-600" : "text-muted-foreground"}`}>
                          {formatDate(b.due_date)} · {when}
                        </p>
                      </div>
                    </div>
                    <p className="text-sm font-semibold tabular-nums shrink-0 ml-4">{formatINR(parseFloat(b.amount_due))}</p>
                  </div>
                );
              })}
            </CardContent>
          </Card>
        );
      })()}

      {/* Monthly cash-flow chart */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Cash Flow — Income vs Spend</CardTitle>
        </CardHeader>
        <CardContent>
          {summary.monthly_spend.length === 0 ? (
            <p className="text-sm text-muted-foreground py-8 text-center">
              No data yet — upload a statement to get started.
            </p>
          ) : (
            <SpendChart data={summary.monthly_spend} />
          )}
        </CardContent>
      </Card>

      {/* Recent transactions */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Recent Transactions</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {summary.recent_transactions.length === 0 ? (
            <p className="text-sm text-muted-foreground py-8 text-center px-6">No transactions yet.</p>
          ) : (
            <>
            {/* Mobile card list */}
            <div className="sm:hidden divide-y">
              {summary.recent_transactions.map((t) => {
                const amt = parseFloat(t.amount);
                const cat = t.user_category ?? t.category;
                const fx = /^\[([A-Z]{3})\s+([\d,]+(?:\.\d+)?)\]\s*(.*)$/.exec(t.description_raw);
                const cleanDesc = fx ? (fx[3] || t.description_raw) : t.description_raw;
                const title = (t.source === "email" && t.merchant_clean) ? t.merchant_clean : cleanDesc;
                const amtLabel = fx && amt === 0 ? `${fx[2]} ${fx[1]}` : `${amt < 0 ? "−" : "+"}${formatINR(amt)}`;
                return (
                  <div key={t.id} className="p-4 space-y-2">
                    <div className="flex items-start justify-between gap-3">
                      <p className="text-sm truncate min-w-0" title={t.description_raw}>{title}</p>
                      <span className={`shrink-0 font-mono font-medium ${fx && amt === 0 ? "text-amber-600 dark:text-amber-400" : amountColorClass(amt, t.txn_type)}`}>
                        {amtLabel}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-3 text-xs text-muted-foreground">
                      <span className="whitespace-nowrap">{formatDate(t.txn_date)}</span>
                      {cat ? (
                        <Badge variant="secondary" className="text-xs">{cat}</Badge>
                      ) : (
                        <span>—</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            {/* Desktop table */}
            <div className="hidden sm:block overflow-x-auto"><table className="w-full text-sm min-w-[600px]">
              <thead>
                <tr className="border-b bg-muted/40">
                  <th className="px-6 py-3 text-left font-medium text-muted-foreground">Date</th>
                  <th className="px-6 py-3 text-left font-medium text-muted-foreground">Description</th>
                  <th className="px-6 py-3 text-left font-medium text-muted-foreground">Category</th>
                  <th className="px-6 py-3 text-right font-medium text-muted-foreground">Amount</th>
                </tr>
              </thead>
              <tbody>
                {summary.recent_transactions.map((t) => {
                  const amt = parseFloat(t.amount);
                  const cat = t.user_category ?? t.category;
                  const fx = /^\[([A-Z]{3})\s+([\d,]+(?:\.\d+)?)\]\s*(.*)$/.exec(t.description_raw);
                  const cleanDesc = fx ? (fx[3] || t.description_raw) : t.description_raw;
                  const title = (t.source === "email" && t.merchant_clean) ? t.merchant_clean : cleanDesc;
                  const amtLabel = fx && amt === 0 ? `${fx[2]} ${fx[1]}` : `${amt < 0 ? "−" : "+"}${formatINR(amt)}`;
                  return (
                    <tr key={t.id} className="border-b last:border-0 hover:bg-muted/20">
                      <td className="px-6 py-3 text-muted-foreground whitespace-nowrap text-xs">
                        {formatDate(t.txn_date)}
                      </td>
                      <td className="px-6 py-3 max-w-xs">
                        <p className="truncate" title={t.description_raw}>{title}</p>
                        {(t.txn_type === "transfer" || t.txn_type === "cc_payment" || t.observation_count > 1) && (
                          <div className="flex flex-wrap gap-1 mt-1">
                            {t.txn_type === "transfer" && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground border" title="Money moved between accounts — excluded from spend analytics">
                                ↔ Transfer between accounts
                              </span>
                            )}
                            {t.txn_type === "cc_payment" && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground border" title="Credit card bill settlement — individual CC expenses are already counted separately">
                                💳 CC bill settlement
                              </span>
                            )}
                            {t.observation_count > 1 && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600 border border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800" title={`Same transaction seen from ${t.observation_count} sources (e.g. SMS + bank statement) — stored as one row`}>
                                🔗 Matched from {t.observation_count} sources
                              </span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="px-6 py-3">
                        {cat ? (
                          <Badge variant="secondary" className="text-xs">{cat}</Badge>
                        ) : (
                          <span className="text-muted-foreground text-xs">—</span>
                        )}
                      </td>
                      <td className={`px-6 py-3 text-right font-mono font-medium ${fx && amt === 0 ? "text-amber-600 dark:text-amber-400" : amountColorClass(amt, t.txn_type)}`}>
                        {amtLabel}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table></div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
