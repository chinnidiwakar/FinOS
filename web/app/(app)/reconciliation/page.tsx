import { getServerApi } from "@/lib/api/server";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatINR } from "@/lib/utils";
import Link from "next/link";
import type { ReconciliationSummary, AccountReconciliation, DataQuality } from "@/lib/api";
import { AlertTriangle, CheckCircle2, Clock, HelpCircle } from "lucide-react";

export const dynamic = "force-dynamic";

function fmtLocalDate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// Default to the most recently completed calendar month so both opening and
// closing boundary snapshots from monthly statements fall within the 7-day
// verified window instead of pointing at a future FY end date.
function defaultRange(): { from: string; to: string } {
  const now = new Date();
  const first = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const last = new Date(now.getFullYear(), now.getMonth(), 0);
  return { from: fmtLocalDate(first), to: fmtLocalDate(last) };
}

function presetRanges() {
  const now = new Date();
  const today = fmtLocalDate(now);
  const lastMonthFirst = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const lastMonthLast = new Date(now.getFullYear(), now.getMonth(), 0);
  const thisMonthFirst = new Date(now.getFullYear(), now.getMonth(), 1);
  const fyStartYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return [
    { label: "Last month", from: fmtLocalDate(lastMonthFirst), to: fmtLocalDate(lastMonthLast) },
    { label: "This month", from: fmtLocalDate(thisMonthFirst), to: today },
    { label: `FY ${fyStartYear}–${String(fyStartYear + 1).slice(2)} (to date)`, from: `${fyStartYear}-04-01`, to: today },
    { label: `FY ${fyStartYear - 1}–${String(fyStartYear).slice(2)}`, from: `${fyStartYear - 1}-04-01`, to: `${fyStartYear}-03-31` },
  ];
}

function formatDate(s: string) {
  return new Date(s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function QualityBadge({ quality }: { quality: DataQuality }) {
  if (quality === "verified") {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-medium text-green-700 bg-green-50 border border-green-200 rounded px-1.5 py-0.5 dark:text-green-300 dark:bg-green-900/40 dark:border-green-800">
        <CheckCircle2 className="h-2.5 w-2.5" />verified
      </span>
    );
  }
  if (quality === "stale") {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5 dark:text-amber-300 dark:bg-amber-900/40 dark:border-amber-800">
        <Clock className="h-2.5 w-2.5" />stale
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-muted-foreground bg-muted border rounded px-1.5 py-0.5">
      <HelpCircle className="h-2.5 w-2.5" />missing
    </span>
  );
}

function BalanceCell({ balance, asOf, quality }: { balance: string | null; asOf: string | null; quality: DataQuality }) {
  if (!balance) {
    return (
      <div className="text-right">
        <span className="text-muted-foreground text-sm">—</span>
        <div className="mt-0.5"><QualityBadge quality={quality} /></div>
      </div>
    );
  }
  return (
    <div className="text-right">
      <span className="font-mono text-sm font-semibold">{formatINR(parseFloat(balance))}</span>
      {asOf && <p className="text-[10px] text-muted-foreground mt-0.5">{formatDate(asOf)}</p>}
      <div className="mt-0.5"><QualityBadge quality={quality} /></div>
    </div>
  );
}

function BridgeRow({
  label, value, indent = false, total = false, positive, note,
}: {
  label: string;
  value: number;
  indent?: boolean;
  total?: boolean;
  positive?: boolean;
  note?: string;
}) {
  const colorClass = positive === undefined
    ? "text-foreground"
    : positive
    ? "text-green-600"
    : "text-destructive";
  return (
    <div className={`flex items-start justify-between py-2 ${total ? "border-t font-semibold" : ""}`}>
      <div className={`flex flex-col ${indent ? "pl-4" : ""}`}>
        <span className={`text-sm ${total ? "" : "text-muted-foreground"}`}>{label}</span>
        {note && <span className="text-[10px] text-muted-foreground">{note}</span>}
      </div>
      <span className={`font-mono text-sm ${colorClass} ${total ? "font-bold" : ""}`}>
        {formatINR(Math.abs(value))}
        {value < 0 ? " (out)" : ""}
      </span>
    </div>
  );
}

function ResidualBanner({ residual, isPartial }: { residual: string | null; isPartial: boolean }) {
  if (isPartial) {
    return (
      <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 flex items-start gap-3 dark:border-amber-900 dark:bg-amber-950/30">
        <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
        <div>
          <p className="text-sm font-medium text-amber-800 dark:text-amber-300">Partial reconciliation</p>
          <p className="text-xs text-amber-700 dark:text-amber-400/90 mt-0.5">
            One or more accounts are missing a verified balance snapshot at the period boundary.
            Upload bank statements or manually record balances to complete reconciliation.{" "}
            <Link href="/upload" className="underline">Upload a statement →</Link>
          </p>
        </div>
      </div>
    );
  }
  if (!residual) return null;
  const r = parseFloat(residual);
  const absR = Math.abs(r);
  if (absR < 100) {
    return (
      <div className="rounded-lg border border-green-200 bg-green-50 px-4 py-3 flex items-start gap-3 dark:border-green-900 dark:bg-green-950/30">
        <CheckCircle2 className="h-4 w-4 text-green-600 dark:text-green-400 shrink-0 mt-0.5" />
        <div>
          <p className="text-sm font-medium text-green-800 dark:text-green-300">Fully reconciled</p>
          <p className="text-xs text-green-700 dark:text-green-400/90 mt-0.5">
            Residual is {formatINR(absR)} — within rounding tolerance. Every rupee accounted for.
          </p>
        </div>
      </div>
    );
  }
  const sign = r > 0 ? "+" : "−";
  const isAmber = absR < 10000;
  return isAmber ? (
    <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 flex items-start gap-3 dark:border-amber-900 dark:bg-amber-950/30">
      <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
      <div>
        <p className="text-sm font-medium text-amber-800 dark:text-amber-300">Residual: {sign}{formatINR(absR)}</p>
        <p className="text-xs text-amber-700 dark:text-amber-400/90 mt-0.5">
          {r > 0
            ? "Bank balances grew more than tracked income/spend explains — possible untracked income or missing expense transactions."
            : "Bank balances shrank more than tracked spend explains — possible untracked spend or missing income."}
          {" "}Check the suspicious transfers table below and review uncategorized transactions.
        </p>
      </div>
    </div>
  ) : (
    <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 flex items-start gap-3 dark:border-red-900 dark:bg-red-950/30">
      <AlertTriangle className="h-4 w-4 text-red-600 dark:text-red-400 shrink-0 mt-0.5" />
      <div>
        <p className="text-sm font-medium text-red-800 dark:text-red-300">Residual: {sign}{formatINR(absR)}</p>
        <p className="text-xs text-red-700 dark:text-red-400/90 mt-0.5">
          {r > 0
            ? "Bank balances grew more than tracked income/spend explains — possible untracked income or missing expense transactions."
            : "Bank balances shrank more than tracked spend explains — possible untracked spend or missing income."}
          {" "}Check the suspicious transfers table below and review uncategorized transactions.
        </p>
      </div>
    </div>
  );
}

export default async function ReconciliationPage({
  searchParams,
}: {
  searchParams: Promise<{ from?: string; to?: string }>;
}) {
  const params = await searchParams;
  const defaults = defaultRange();
  const from = params.from ?? defaults.from;
  const to = params.to ?? defaults.to;

  const api = await getServerApi();
  let summary: ReconciliationSummary | null = null;
  try {
    summary = await api.reconciliation.summary(from, to);
  } catch {
    // API offline or not authenticated
  }

  const income      = summary ? parseFloat(summary.income) : 0;
  const spend       = summary ? parseFloat(summary.spend) : 0;
  const netSavings  = summary ? parseFloat(summary.net_savings) : 0;
  const investments = summary ? parseFloat(summary.investment_outflow) : 0;
  const ccPayment   = summary ? parseFloat(summary.cc_payment_outflow) : 0;
  const counterpartyNet = summary ? parseFloat(summary.counterparty_net ?? "0") : 0;
  const expected    = summary ? parseFloat(summary.expected_delta_cash) : 0;
  const actual      = summary?.actual_delta_cash != null ? parseFloat(summary.actual_delta_cash) : null;

  function fyLabel(f: string, t: string) {
    const fy = f.slice(0, 4);
    const ty = t.slice(0, 4);
    if (parseInt(ty) === parseInt(fy) + 1 && f.endsWith("-04-01") && t.endsWith("-03-31")) {
      return `FY${fy.slice(2)}–${ty.slice(2)}`;
    }
    return `${formatDate(f)} – ${formatDate(t)}`;
  }

  return (
    <div className="space-y-6">
      {/* Header + date range nav */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Reconciliation</h1>
          <p className="text-muted-foreground text-sm">
            Bridge formula: does tracked income minus spend equal real bank balance change?
          </p>
        </div>
        <form method="GET" className="flex flex-wrap items-end gap-2 text-sm">
          <div className="flex flex-col gap-1">
            <label className="text-[10px] text-muted-foreground uppercase tracking-wide">From</label>
            <input type="date" name="from" defaultValue={from}
              className="rounded border bg-background px-2 py-1 text-sm" />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-[10px] text-muted-foreground uppercase tracking-wide">To</label>
            <input type="date" name="to" defaultValue={to}
              className="rounded border bg-background px-2 py-1 text-sm" />
          </div>
          <button type="submit"
            className="rounded border bg-primary text-primary-foreground px-3 py-1.5 text-sm hover:opacity-90">
            Apply
          </button>
        </form>
      </div>

      {/* Quick period presets */}
      <div className="flex flex-wrap gap-2">
        {presetRanges().map(p => {
          const active = p.from === from && p.to === to;
          return (
            <Link
              key={p.label}
              href={`/reconciliation?from=${p.from}&to=${p.to}`}
              className={`px-3 py-1 rounded-full text-xs font-medium border transition-colors ${
                active
                  ? "bg-primary text-primary-foreground border-primary"
                  : "bg-background hover:bg-muted border-input"
              }`}
            >
              {p.label}
            </Link>
          );
        })}
      </div>

      {!summary ? (
        <p className="text-muted-foreground text-sm">Could not reach the API.</p>
      ) : (
        <>
          <p className="text-sm text-muted-foreground -mt-2">
            Period: <strong>{fyLabel(from, to)}</strong> — {formatDate(from)} to {formatDate(to)}
          </p>

          {/* Residual / status banner */}
          <ResidualBanner residual={summary.residual} isPartial={summary.is_partial} />

          {/* Bridge waterfall */}
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-base">Bridge formula</CardTitle>
              <p className="text-xs text-muted-foreground">
                Investments and CC payments are not spend — but they do reduce cash in your bank accounts.
              </p>
            </CardHeader>
            <CardContent className="divide-y">
              <BridgeRow label="Income" value={income} positive />
              <BridgeRow label="Spend" value={-spend} indent />
              <BridgeRow label="Net Savings" value={netSavings} total
                positive={netSavings >= 0}
                note="Income − Spend (same filter as Spend Analysis)" />
              <BridgeRow label="Investment outflow" value={-investments} indent
                note="SIPs, stock purchases — leave bank accounts but aren't 'spend'" />
              <BridgeRow label="CC payment outflow" value={-ccPayment} indent
                note="Bank debit when paying CC bill — card-side ack leg excluded" />
              {counterpartyNet !== 0 && (
                <BridgeRow label="Not-my-money flows" value={counterpartyNet} indent
                  note="Money held for / owed to others moving through your accounts — not income or spend" />
              )}
              <BridgeRow label="Expected Δ cash" value={expected} total
                positive={expected >= 0}
                note="What your bank balances should have changed by" />
              {actual !== null ? (
                <BridgeRow label="Actual Δ cash" value={actual} total
                  positive={actual >= 0}
                  note="Real closing − opening balance across all savings/current accounts" />
              ) : (
                <div className="flex items-center justify-between py-2 border-t">
                  <span className="text-sm font-semibold">Actual Δ cash</span>
                  <span className="text-sm text-muted-foreground italic">incomplete (see accounts below)</span>
                </div>
              )}
              {summary.residual !== null && (
                <BridgeRow
                  label="Residual"
                  value={parseFloat(summary.residual)}
                  total
                  positive={Math.abs(parseFloat(summary.residual)) < 100}
                  note="Actual − Expected  ·  ≈0 means fully reconciled"
                />
              )}
            </CardContent>
          </Card>

          {/* Per-account balance table */}
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-base">Account snapshots</CardTitle>
              <p className="text-xs text-muted-foreground">
                Verified = balance within 7 days of the boundary date.
                Upload a statement to fill missing entries.{" "}
                <Link href="/upload" className="underline text-primary">Upload →</Link>
              </p>
            </CardHeader>
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b bg-muted/30">
                      <th className="text-left px-4 py-2 font-medium text-xs text-muted-foreground">Account</th>
                      <th className="text-right px-4 py-2 font-medium text-xs text-muted-foreground">Opening</th>
                      <th className="text-right px-4 py-2 font-medium text-xs text-muted-foreground">Closing</th>
                      <th className="text-right px-4 py-2 font-medium text-xs text-muted-foreground">Δ Cash</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.accounts.map((acc: AccountReconciliation) => (
                      <tr key={acc.holding_id} className="border-b last:border-0 hover:bg-muted/20">
                        <td className="px-4 py-3">
                          <p className="font-medium">{acc.nickname}</p>
                          {acc.institution && (
                            <p className="text-[10px] text-muted-foreground">{acc.institution}</p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <BalanceCell balance={acc.opening_balance} asOf={acc.opening_as_of} quality={acc.opening_quality} />
                        </td>
                        <td className="px-4 py-3">
                          <BalanceCell balance={acc.closing_balance} asOf={acc.closing_as_of} quality={acc.closing_quality} />
                        </td>
                        <td className="px-4 py-3 text-right">
                          {acc.delta !== null ? (
                            <span className={`font-mono font-semibold ${parseFloat(acc.delta) >= 0 ? "text-green-600" : "text-destructive"}`}>
                              {parseFloat(acc.delta) >= 0 ? "+" : "−"}{formatINR(Math.abs(parseFloat(acc.delta)))}
                            </span>
                          ) : (
                            <span className="text-muted-foreground text-sm">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                    {summary.accounts.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-4 py-6 text-center text-muted-foreground text-sm">
                          No savings/current accounts found.{" "}
                          <Link href="/accounts" className="underline text-primary">Add one →</Link>
                        </td>
                      </tr>
                    )}
                  </tbody>
                  {actual !== null && (
                    <tfoot>
                      <tr className="border-t bg-muted/30 font-semibold">
                        <td className="px-4 py-2 text-sm" colSpan={3}>Total Actual Δ Cash</td>
                        <td className={`px-4 py-2 text-right font-mono text-sm ${actual >= 0 ? "text-green-600" : "text-destructive"}`}>
                          {actual >= 0 ? "+" : "−"}{formatINR(Math.abs(actual))}
                        </td>
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </CardContent>
          </Card>

          {/* Suspicious transfers */}
          {summary.suspicious_transfers.length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-base flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-500" />
                  Suspicious transfers
                  <span className="ml-1 text-xs font-normal text-muted-foreground">
                    ({summary.suspicious_transfers.length})
                  </span>
                </CardTitle>
                <p className="text-xs text-muted-foreground">
                  Transactions classified as &quot;transfer&quot; with no matching opposite leg on another of your accounts.
                  A real self-transfer should have a corresponding credit on another account within ±3 days and ±₹1.
                  If these are actually expenses, recategorize them in Transactions.
                </p>
              </CardHeader>
              <CardContent className="p-0">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b bg-muted/30">
                      <th className="text-left px-4 py-2 font-medium text-xs text-muted-foreground">Date</th>
                      <th className="text-left px-4 py-2 font-medium text-xs text-muted-foreground">Description</th>
                      <th className="text-left px-4 py-2 font-medium text-xs text-muted-foreground">Account</th>
                      <th className="text-right px-4 py-2 font-medium text-xs text-muted-foreground">Amount</th>
                      <th className="px-4 py-2"></th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.suspicious_transfers.map(t => (
                      <tr key={t.id} className="border-b last:border-0 hover:bg-muted/20">
                        <td className="px-4 py-2 whitespace-nowrap text-muted-foreground">{formatDate(t.txn_date)}</td>
                        <td className="px-4 py-2 font-mono text-xs max-w-xs truncate">{t.description_raw}</td>
                        <td className="px-4 py-2 text-muted-foreground text-xs">{t.account_nickname}</td>
                        <td className={`px-4 py-2 text-right font-mono font-semibold ${parseFloat(t.amount) < 0 ? "text-destructive" : "text-green-600"}`}>
                          {formatINR(Math.abs(parseFloat(t.amount)))}
                        </td>
                        <td className="px-4 py-2">
                          <Link
                            href={`/transactions?txn_id=${t.id}`}
                            className="text-[10px] text-primary underline whitespace-nowrap"
                          >
                            Review →
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}

          {summary.suspicious_transfers.length === 0 && (
            <p className="text-xs text-muted-foreground">
              No suspicious transfers — every &quot;transfer&quot; tagged transaction has a matching leg on another account.
            </p>
          )}
        </>
      )}
    </div>
  );
}
