import { getServerApi } from "@/lib/api/server";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SpendClient } from "./spend-client";
import { RecurringPanel } from "./recurring-panel";
import { DailyBurnChart } from "@/components/daily-burn-chart";
import { formatINR } from "@/lib/utils";
import { TrendingDown, TrendingUp, Minus, ArrowUpRight, ArrowDownRight, Store } from "lucide-react";
import { CashflowCard } from "./cashflow-card";
import Link from "next/link";
import type { SpendSummary } from "@/lib/api";

export const dynamic = "force-dynamic";

function prevMonth(m: string) {
  const [y, mo] = m.split("-").map(Number);
  return mo === 1 ? `${y - 1}-12` : `${y}-${String(mo - 1).padStart(2, "0")}`;
}
function nextMonth(m: string) {
  const [y, mo] = m.split("-").map(Number);
  return mo === 12 ? `${y + 1}-01` : `${y}-${String(mo + 1).padStart(2, "0")}`;
}
function monthLabel(m: string) {
  const [y, mo] = m.split("-").map(Number);
  return new Date(y, mo - 1).toLocaleString("en-IN", { month: "long", year: "numeric" });
}
function currentMonth() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

function DeltaBadge({ current, prev, higherIsBetter = false }: { current: number; prev: number; higherIsBetter?: boolean }) {
  if (prev === 0) return null;
  const pct = ((current - prev) / prev) * 100;
  const up = pct > 0;
  // For spend, up is bad (red). For income, up is good (green).
  const good = higherIsBetter ? up : !up;
  const Icon = up ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={`inline-flex items-center gap-0.5 text-xs font-medium ${good ? "text-green-600" : "text-destructive"}`}>
      <Icon className="h-3 w-3" />
      {Math.abs(pct).toFixed(0)}%
    </span>
  );
}

function paceEstimate(summary: SpendSummary, month: string): number | null {
  const today = new Date();
  const [y, m] = month.split("-").map(Number);
  if (today.getFullYear() !== y || today.getMonth() + 1 !== m) return null;
  const dayOfMonth = today.getDate();
  if (summary.prev_daily_spend.length < 3) return null;

  const spendSoFar = parseFloat(summary.total_spend);
  // sum of prev month spend that landed *after* today's day-of-month
  const prevRemainder = summary.prev_daily_spend
    .filter(d => new Date(d.day).getDate() > dayOfMonth)
    .reduce((s, d) => s + parseFloat(d.total), 0);

  return spendSoFar + prevRemainder;
}

export default async function SpendPage({
  searchParams,
}: {
  searchParams: Promise<{ month?: string }>;
}) {
  const params = await searchParams;
  const month = params.month ?? currentMonth();
  const isCurrentMonth = month === currentMonth();

  let summary: SpendSummary | null = null;
  let cashflow: Awaited<ReturnType<typeof api.spend.cashflow>> | null = null;
  let recurring: Awaited<ReturnType<typeof api.spend.recurring>> = [];
  let topMerchants: Awaited<ReturnType<typeof api.spend.breakdown>> = [];
  const api = await getServerApi();
  try {
    [summary, cashflow, recurring, topMerchants] = await Promise.all([
      api.spend.summary(month),
      api.spend.cashflow(month),
      api.spend.recurring(),
      api.spend.breakdown({ month, group_by: "merchant", limit: 8 }),
    ]);
  } catch {
    // API offline
  }

  // Matches the Review list predicate exactly (LLM-unsure OR uncategorized).
  const reviewCount = summary ? summary.review_count : 0;

  return (
    <div className="space-y-6">
      {/* Header + month nav */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Spend Analysis</h1>
          <p className="text-muted-foreground text-sm">
            Review your spending and verify categorization accuracy
          </p>
        </div>
        <div className="flex items-center justify-between gap-2 text-sm sm:justify-end">
          <Link
            href={`?month=${prevMonth(month)}`}
            className="px-3 py-1.5 rounded border hover:bg-muted whitespace-nowrap"
          >
            ← {monthLabel(prevMonth(month)).split(" ")[0]}
          </Link>
          <span className="font-medium px-2 whitespace-nowrap">{monthLabel(month)}</span>
          {isCurrentMonth ? (
            <span className="px-3 py-1.5 rounded border whitespace-nowrap text-muted-foreground/50 cursor-not-allowed">
              {monthLabel(nextMonth(month)).split(" ")[0]} →
            </span>
          ) : (
            <Link
              href={`?month=${nextMonth(month)}`}
              className="px-3 py-1.5 rounded border hover:bg-muted whitespace-nowrap"
            >
              {monthLabel(nextMonth(month)).split(" ")[0]} →
            </Link>
          )}
        </div>
      </div>

      {!summary ? (
        <p className="text-muted-foreground text-sm">Could not reach the API.</p>
      ) : (
        <>
          {/* Insight cards */}
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            {/* Total Spend */}
            <Card>
              <CardHeader className="pb-2 flex flex-row items-center justify-between">
                <CardTitle className="text-xs font-medium text-muted-foreground">Total Spend</CardTitle>
                <TrendingDown className="h-3.5 w-3.5 text-destructive" />
              </CardHeader>
              <CardContent className="space-y-0.5">
                <p className="text-xl font-bold text-destructive">
                  {formatINR(parseFloat(summary.total_spend))}
                </p>
                <div className="flex items-center gap-1.5 flex-wrap">
                  <DeltaBadge current={parseFloat(summary.total_spend)} prev={parseFloat(summary.prev_total_spend)} />
                  {summary.provisional_count > 0 && (
                    <span className="text-[10px] text-yellow-600">{summary.provisional_count} provisional</span>
                  )}
                </div>
              </CardContent>
            </Card>

            {/* Total Income */}
            <Card>
              <CardHeader className="pb-2 flex flex-row items-center justify-between">
                <CardTitle className="text-xs font-medium text-muted-foreground">Total Income</CardTitle>
                <TrendingUp className="h-3.5 w-3.5 text-green-600" />
              </CardHeader>
              <CardContent className="space-y-0.5">
                <p className="text-xl font-bold text-green-600">
                  {formatINR(parseFloat(summary.total_income))}
                </p>
                <DeltaBadge current={parseFloat(summary.total_income)} prev={parseFloat(summary.prev_total_income)} higherIsBetter />
              </CardContent>
            </Card>

            {/* Net Saved */}
            {(() => {
              const income = parseFloat(summary.total_income);
              const spend  = parseFloat(summary.total_spend);
              const net    = income - spend;
              const rate   = income > 0 ? Math.round((net / income) * 100) : null;
              const positive = net >= 0;
              return (
                <Card>
                  <CardHeader className="pb-2 flex flex-row items-center justify-between">
                    <CardTitle className="text-xs font-medium text-muted-foreground">Net Saved</CardTitle>
                    <Minus className="h-3.5 w-3.5 text-muted-foreground" />
                  </CardHeader>
                  <CardContent className="space-y-0.5">
                    <p className={`text-xl font-bold ${positive ? "text-green-600" : "text-destructive"}`}>
                      {positive ? "" : "−"}{formatINR(Math.abs(net))}
                    </p>
                    {rate !== null && (
                      <p className="text-xs text-muted-foreground">
                        {rate >= 0 ? `${rate}% savings rate` : `${Math.abs(rate)}% overspend`}
                      </p>
                    )}
                  </CardContent>
                </Card>
              );
            })()}

            {/* Spend Pace / Final */}
            {(() => {
              const pace = paceEstimate(summary, month);
              const spendVal = parseFloat(summary.total_spend);
              if (!isCurrentMonth) {
                // Past month — show final
                return (
                  <Card>
                    <CardHeader className="pb-2 flex flex-row items-center justify-between">
                      <CardTitle className="text-xs font-medium text-muted-foreground">Final Spend</CardTitle>
                      <TrendingDown className="h-3.5 w-3.5 text-muted-foreground" />
                    </CardHeader>
                    <CardContent className="space-y-0.5">
                      <p className="text-xl font-bold">{formatINR(spendVal)}</p>
                      <p className="text-xs text-muted-foreground">month closed</p>
                    </CardContent>
                  </Card>
                );
              }
              if (pace === null) {
                // Not enough prior data — skip pace card, show review status instead
                return (
                  <Card>
                    <CardHeader className="pb-2">
                      <CardTitle className="text-xs font-medium text-muted-foreground">To Review</CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-0.5">
                      <p className={`text-xl font-bold ${reviewCount > 0 ? "text-yellow-600" : "text-muted-foreground"}`}>
                        {reviewCount}
                      </p>
                      <p className="text-xs text-muted-foreground">transactions</p>
                    </CardContent>
                  </Card>
                );
              }
              return (
                <Card>
                  <CardHeader className="pb-2 flex flex-row items-center justify-between">
                    <CardTitle className="text-xs font-medium text-muted-foreground">Pace estimate</CardTitle>
                    <TrendingDown className="h-3.5 w-3.5 text-muted-foreground" />
                  </CardHeader>
                  <CardContent className="space-y-0.5">
                    <p className="text-xl font-bold">{formatINR(pace)}</p>
                    <p className="text-xs text-muted-foreground">projected month-end</p>
                  </CardContent>
                </Card>
              );
            })()}
          </div>

          {/* Review status line (replaces old Uncategorized / Auto-cat cards) */}
          {reviewCount > 0 && (() => {
            // needs_review (LLM-unsure) and uncategorized are disjoint, so the
            // uncertain count is whatever's left after the uncategorized ones.
            const uncertain = reviewCount - summary.uncategorized_count;
            const parts = [
              summary.uncategorized_count > 0 && `${summary.uncategorized_count} uncategorized`,
              uncertain > 0 && `${uncertain} uncertain`,
            ].filter(Boolean);
            return (
              <p className="text-xs text-yellow-600 -mt-2">
                ⚠ {parts.join(" · ")} — open the <strong>Review</strong> tab to fix.
              </p>
            );
          })()}

          {/* Daily burn chart */}
          {summary.daily_spend.length > 0 && (
            <Card>
              <CardHeader className="pb-1">
                <CardTitle className="text-sm font-medium">
                  Cumulative spend
                  {summary.prev_daily_spend.length > 0 && (
                    <span className="text-xs text-muted-foreground font-normal ml-2">— dashed = last month</span>
                  )}
                </CardTitle>
              </CardHeader>
              <CardContent className="pt-0 pb-3">
                <DailyBurnChart
                  daily={summary.daily_spend}
                  prevDaily={summary.prev_daily_spend}
                  month={month}
                />
              </CardContent>
            </Card>
          )}

          {/* Money allocation — all outflows by type, clickable drill-down.
              key={month} forces a remount on month change so any expanded
              drill-down (held in client useState) resets instead of showing the
              previous month's transactions. */}
          {cashflow && <CashflowCard key={`cashflow-${month}`} cashflow={cashflow} month={month} />}

          {/* Main interactive area — keyed on month for the same reason. */}
          <SpendClient key={`spend-${month}`} summary={summary} month={month} reviewCount={reviewCount} />

          {/* Top Merchants */}
          {topMerchants.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                  <Store className="h-4 w-4" />
                  Top Merchants
                </CardTitle>
                <p className="text-xs text-muted-foreground">
                  Highest-spend merchants this month (select a category to filter)
                </p>
              </CardHeader>
              <CardContent className="p-0">
                <table className="w-full text-sm">
                  <tbody>
                    {topMerchants.map(m => (
                      <tr key={m.label} className="border-b last:border-0 hover:bg-muted/20">
                        <td className="px-4 py-2 font-medium">{m.label}</td>
                        <td className="px-4 py-2 text-muted-foreground text-xs">{m.txn_count} txn{m.txn_count !== 1 ? "s" : ""}</td>
                        <td className="px-4 py-2 text-right font-mono text-sm font-semibold text-destructive">
                          {formatINR(parseFloat(m.total))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}

          {/* Recurring transactions */}
          {recurring.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                  🔁 Recurring Charges
                </CardTitle>
                <p className="text-xs text-muted-foreground">
                  Detected mandates, SIPs, and monthly recurring payments.
                </p>
              </CardHeader>
              <CardContent className="p-0">
                <RecurringPanel initial={recurring} />
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
