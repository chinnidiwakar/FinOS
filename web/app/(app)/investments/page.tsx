import { getServerApi } from "@/lib/api/server";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ScrollHint } from "@/components/ui/scroll-hint";
import { formatINR, formatDate, formatRelativeTime } from "@/lib/utils";
import { TrendingUp, TrendingDown, RefreshCw, Info } from "lucide-react";
import type { InvestmentHolding, TypeSummary } from "@/lib/api";
import Link from "next/link";

export const dynamic = "force-dynamic";

function PnlCell({ pnl, pct }: { pnl: number | null; pct: number | null }) {
  if (pnl === null) return <span className="text-muted-foreground text-xs">—</span>;
  const pos = pnl >= 0;
  return (
    <div className="text-right">
      <p className={`text-sm font-medium tabular-nums ${pos ? "text-green-600" : "text-destructive"}`}>
        {pos ? "+" : "−"}{formatINR(Math.abs(pnl))}
      </p>
      <p className={`text-xs ${pos ? "text-green-600" : "text-destructive"}`}>
        {pos ? "▲" : "▼"} {Math.abs(pct ?? 0).toFixed(2)}%
      </p>
    </div>
  );
}

function TypePill({ t, active }: { t: TypeSummary; active: boolean }) {
  return (
    <Link
      href={`?tab=${t.holding_type}`}
      className={`px-3 py-2 rounded-lg text-sm font-medium border transition-all ${
        active
          ? "bg-primary text-primary-foreground border-primary"
          : "bg-background hover:bg-muted border-input"
      }`}
    >
      <span>{t.label}</span>
      <span className="ml-1.5 text-xs opacity-70">{t.count}</span>
    </Link>
  );
}

function HoldingsTable({ holdings }: { holdings: InvestmentHolding[] }) {
  if (holdings.length === 0) {
    return <p className="text-sm text-muted-foreground py-8 text-center">No holdings in this category.</p>;
  }
  return (
    <>
    <ScrollHint />
    <div className="overflow-x-auto"><table className="w-full text-sm min-w-[500px]">
      <thead>
        <tr className="border-b bg-muted/40">
          <th className="px-4 py-2.5 text-left font-medium text-muted-foreground">Name</th>
          <th className="px-4 py-2.5 text-right font-medium text-muted-foreground">Units / Qty</th>
          <th className="px-4 py-2.5 text-right font-medium text-muted-foreground">Invested</th>
          <th className="px-4 py-2.5 text-right font-medium text-muted-foreground">Current</th>
          <th className="px-4 py-2.5 text-right font-medium text-muted-foreground">P&L</th>
        </tr>
      </thead>
      <tbody>
        {holdings.map(h => (
          <tr key={h.id} className="border-b last:border-0 hover:bg-muted/20">
            <td className="px-4 py-2.5">
              {h.trading_symbol && (
                <p className="font-semibold text-sm">{h.trading_symbol}</p>
              )}
              <p className={h.trading_symbol ? "text-xs text-muted-foreground truncate max-w-[220px]" : "font-medium truncate max-w-[220px]"} title={h.nickname}>
                {h.nickname}
              </p>
              {h.broker && !/^\d+$/.test(h.broker) && (
                <p className="text-xs text-muted-foreground">{h.broker}</p>
              )}
            </td>
            <td className="px-4 py-2.5 text-right tabular-nums text-muted-foreground text-xs">
              {h.quantity > 0 ? h.quantity.toLocaleString("en-IN", { maximumFractionDigits: 3 }) : "—"}
            </td>
            <td className="px-4 py-2.5 text-right tabular-nums">{formatINR(h.invested_value)}</td>
            <td className="px-4 py-2.5 text-right tabular-nums font-medium">
              {h.current_value !== null ? formatINR(h.current_value) : "—"}
            </td>
            <td className="px-4 py-2.5">
              <PnlCell pnl={h.pnl} pct={h.pnl_pct} />
            </td>
          </tr>
        ))}
      </tbody>
    </table></div>
    </>
  );
}

function MFSection({ holdings }: { holdings: InvestmentHolding[] }) {
  // Group by subtype
  const groups: Record<string, InvestmentHolding[]> = {};
  for (const h of holdings) {
    const key = h.subtype || "Other";
    if (!groups[key]) groups[key] = [];
    groups[key].push(h);
  }
  const ORDER = ["Equity", "Liquid / Debt", "Gold", "Hybrid", "International", "Index", "Other"];
  const sorted = ORDER.filter(k => groups[k]).concat(Object.keys(groups).filter(k => !ORDER.includes(k)));

  return (
    <div className="space-y-4">
      {sorted.map(subtype => (
        <Card key={subtype}>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">{subtype}</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <HoldingsTable holdings={groups[subtype]} />
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

export default async function InvestmentsPage({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const params = await searchParams;
  const activeTab = params.tab ?? "all";

  let portfolio: Awaited<ReturnType<typeof api.investments.portfolio>> | null = null;
  let zerodhaStatus: Awaited<ReturnType<typeof api.connectors.zerodhaStatus>> | null = null;
  const api = await getServerApi();
  try {
    [portfolio, zerodhaStatus] = await Promise.all([
      api.investments.portfolio(),
      api.connectors.zerodhaStatus().catch(() => null),
    ]);
  } catch {
    // API offline
  }

  if (!portfolio) {
    return (
      <div className="flex items-center justify-center h-64 text-muted-foreground text-sm">
        Could not reach the API.
      </div>
    );
  }

  const { holdings, total_invested, total_current, total_pnl, total_pnl_pct, by_type, last_synced } = portfolio;
  const isProfit = total_pnl >= 0;

  const filtered = activeTab === "all"
    ? holdings
    : holdings.filter(h => h.holding_type === activeTab);

  const activeTypeSummary = activeTab !== "all"
    ? by_type.find(t => t.holding_type === activeTab)
    : null;

  const trackedTypes = by_type.filter(t => t.tracks_returns);
  const balanceOnlyTypes = by_type.filter(t => !t.tracks_returns);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Investments</h1>
          <p className="text-muted-foreground text-sm">
            Equity · ETFs · Mutual Funds
            {last_synced && <span className="ml-1">· as of {formatDate(last_synced)}</span>}
          </p>
        </div>
        <div className="text-right text-xs text-muted-foreground flex items-start gap-1.5 max-w-[200px]">
          <Info className="h-3.5 w-3.5 mt-0.5 shrink-0" />
          <span>Ask Claude to <em>&quot;sync investments&quot;</em></span>
        </div>
      </div>

      {zerodhaStatus?.configured && !zerodhaStatus.token_connected && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-500/40 bg-amber-50/70 dark:bg-amber-950/30 px-3.5 py-2.5 text-sm text-amber-800 dark:text-amber-300">
          <span>
            <strong>Zerodha session expired</strong> — reconnect Kite to sync your latest stock &amp; mutual fund values.
          </span>
          <Link href="/connections" className="font-medium underline underline-offset-2 whitespace-nowrap">
            Reconnect Zerodha →
          </Link>
        </div>
      )}

      {holdings.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 gap-3 text-muted-foreground">
            <RefreshCw className="h-10 w-10 opacity-30" />
            <p className="text-sm font-medium">No investment data yet</p>
            <p className="text-xs text-center max-w-sm">
              Connect <Link href="/connections" className="underline text-primary">Zerodha / Groww / MFCentral</Link> for stocks &amp; mutual funds, or add holdings in{" "}
              <Link href="/investments/nps" className="underline text-primary">NPS</Link> and{" "}
              <Link href="/investments/gold" className="underline text-primary">Gold &amp; Silver</Link>.
            </p>
          </CardContent>
        </Card>
      ) : (
        <>
          {/* Summary */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              { label: "Invested", value: formatINR(total_invested), color: "", caption: "Across holdings with a recorded cost basis" },
              { label: "Current Value", value: formatINR(total_current), color: "", caption: "All holdings, incl. balance-only" },
              { label: "Total P&L", value: `${isProfit ? "+" : "−"}${formatINR(Math.abs(total_pnl))}`, color: isProfit ? "text-green-600" : "text-destructive", caption: "Tracked investments only" },
              { label: "Returns", value: `${isProfit ? "+" : ""}${total_pnl_pct.toFixed(2)}%`, color: isProfit ? "text-green-600" : "text-destructive", caption: "Tracked investments only" },
            ].map(s => (
              <Card key={s.label}>
                <CardHeader className="pb-1">
                  <CardTitle className="text-xs font-medium text-muted-foreground">{s.label}</CardTitle>
                </CardHeader>
                <CardContent>
                  <p className={`text-xl font-bold ${s.color}`}>{s.value}</p>
                  <p className="text-[11px] text-muted-foreground mt-0.5">{s.caption}</p>
                </CardContent>
              </Card>
            ))}
          </div>

          {/* Type summary cards — segregated: returns-tracking types vs balance-only types */}
          <div className="space-y-4">
            {trackedTypes.length > 0 && (
              <div className="space-y-2">
                {balanceOnlyTypes.length > 0 && (
                  <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Tracked Returns</p>
                )}
                <div className="grid gap-3 sm:grid-cols-3">
                  {trackedTypes.map(t => {
                    const pos = (t.pnl ?? 0) >= 0;
                    return (
                      <Link key={t.holding_type} href={`?tab=${t.holding_type}`}>
                        <Card className={`cursor-pointer transition-all hover:shadow-md ${activeTab === t.holding_type ? "ring-2 ring-primary" : ""}`}>
                          <CardContent className="pt-4 pb-3">
                            <div className="flex items-center justify-between">
                              <div>
                                <p className="text-sm font-semibold">{t.label}</p>
                                <p className="text-xs text-muted-foreground">{t.count} holdings</p>
                              </div>
                              {pos ? <TrendingUp className="h-5 w-5 text-green-500" /> : <TrendingDown className="h-5 w-5 text-destructive" />}
                            </div>
                            <p className="text-lg font-bold mt-2">{formatINR(t.current)}</p>
                            <p className={`text-xs ${pos ? "text-green-600" : "text-destructive"}`}>
                              {pos ? "+" : "−"}{formatINR(Math.abs(t.pnl ?? 0))} ({pos ? "▲" : "▼"}{Math.abs(t.pnl_pct ?? 0).toFixed(2)}%)
                            </p>
                            {t.last_synced_at && (
                              <p className="text-[11px] text-muted-foreground mt-1">Updated {formatRelativeTime(t.last_synced_at)}</p>
                            )}
                          </CardContent>
                        </Card>
                      </Link>
                    );
                  })}
                </div>
              </div>
            )}

            {balanceOnlyTypes.length > 0 && (
              <div className="space-y-2">
                {trackedTypes.length > 0 && (
                  <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Balance Only — no cost basis on file</p>
                )}
                <div className="grid gap-3 sm:grid-cols-3">
                  {balanceOnlyTypes.map(t => (
                    <Link key={t.holding_type} href={`?tab=${t.holding_type}`}>
                      <Card className={`cursor-pointer transition-all hover:shadow-md ${activeTab === t.holding_type ? "ring-2 ring-primary" : ""}`}>
                        <CardContent className="pt-4 pb-3">
                          <div className="flex items-center justify-between">
                            <div>
                              <p className="text-sm font-semibold">{t.label}</p>
                              <p className="text-xs text-muted-foreground">{t.count} holdings</p>
                            </div>
                          </div>
                          <p className="text-lg font-bold mt-2">{formatINR(t.current)}</p>
                          <p className="text-xs text-muted-foreground">Balance only · no returns tracked</p>
                          {t.last_synced_at && (
                            <p className="text-[11px] text-muted-foreground mt-1">Updated {formatRelativeTime(t.last_synced_at)}</p>
                          )}
                        </CardContent>
                      </Card>
                    </Link>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Filter tabs */}
          <div className="flex flex-wrap gap-2 items-center">
            <Link
              href="/investments"
              className={`px-3 py-2 rounded-lg text-sm font-medium border transition-all ${
                activeTab === "all"
                  ? "bg-primary text-primary-foreground border-primary"
                  : "bg-background hover:bg-muted border-input"
              }`}
            >
              All <span className="ml-1 opacity-70 text-xs">{holdings.length}</span>
            </Link>
            {by_type.map(t => (
              <TypePill key={t.holding_type} t={t} active={activeTab === t.holding_type} />
            ))}
          </div>

          {/* Active type sub-summary */}
          {activeTypeSummary && (
            <div className="text-sm text-muted-foreground">
              Showing {activeTypeSummary.label} ·{" "}
              Current {formatINR(activeTypeSummary.current)}
              {activeTypeSummary.tracks_returns ? (
                <>
                  {" "}· Invested {formatINR(activeTypeSummary.invested)} ·{" "}
                  <span className={(activeTypeSummary.pnl ?? 0) >= 0 ? "text-green-600" : "text-destructive"}>
                    {(activeTypeSummary.pnl ?? 0) >= 0 ? "+" : "−"}{formatINR(Math.abs(activeTypeSummary.pnl ?? 0))} ({(activeTypeSummary.pnl_pct ?? 0).toFixed(2)}%)
                  </span>
                </>
              ) : (
                <span className="ml-1">· no cost basis on file (balance only)</span>
              )}
              {activeTypeSummary.last_synced_at && (
                <span className="ml-1">· updated {formatRelativeTime(activeTypeSummary.last_synced_at)}</span>
              )}
            </div>
          )}

          {/* Holdings */}
          {activeTab === "mutual_fund" ? (
            <MFSection holdings={filtered} />
          ) : (
            <Card>
              <CardContent className="p-0">
                <HoldingsTable holdings={filtered} />
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
