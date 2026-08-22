"use client";

import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatINR, formatDate } from "@/lib/utils";
import { api, type CashflowSummary, type Transaction } from "@/lib/api";
import { ChevronDown, ChevronRight, Info, Loader2 } from "lucide-react";

const ALLOCATION_COLOR: Record<string, string> = {
  expense:    "hsl(var(--destructive))",
  investment: "#6366f1",
  transfer:   "#0ea5e9",
  cc_payment: "#94a3b8",
};

// Map allocation bucket → the drill-down filter the API understands.
// "expense" is a bucket (standard + loan_payment + refund), not a raw txn_type.
const TYPE_TO_TXN_TYPE: Record<string, string> = {
  expense:    "expense",
  investment: "investment",
  transfer:   "transfer",
  cc_payment: "cc_payment",
};

interface Props {
  cashflow: CashflowSummary;
  month: string;
}

interface DrillState {
  type: string;
  txns: Transaction[];
  loading: boolean;
}

export function CashflowCard({ cashflow, month }: Props) {
  const totalOut = parseFloat(cashflow.total_out);
  const totalIn  = parseFloat(cashflow.total_in);

  const [drill, setDrill] = useState<DrillState | null>(null);

  async function toggleDrill(type: string) {
    if (drill?.type === type) {
      setDrill(null);
      return;
    }
    setDrill({ type, txns: [], loading: true });
    const txn_type_filter = TYPE_TO_TXN_TYPE[type];
    const data = await api.spend.transactions({
      month,
      txn_type_filter,
      sort: "amount",
      page_size: 50,
    });
    setDrill({ type, txns: data.items, loading: false });
  }

  if (totalOut === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-2">
          <div>
            <CardTitle className="text-base">Where did the money go?</CardTitle>
            <p className="text-xs text-muted-foreground mt-0.5">
              All outflows · Income {formatINR(totalIn)}
            </p>
          </div>
          <span className="text-lg font-bold tabular-nums shrink-0">{formatINR(totalOut)}</span>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 pb-4">
        {/* Stacked bar */}
        <div className="flex h-3 rounded-full overflow-hidden gap-px">
          {cashflow.items.filter(i => !i.excluded_from_total).map(item => (
            <div
              key={item.type}
              style={{ width: `${item.pct}%`, backgroundColor: ALLOCATION_COLOR[item.type] ?? "#9ca3af" }}
              title={`${item.label}: ${item.pct.toFixed(0)}%`}
            />
          ))}
        </div>

        {/* Clickable allocation rows */}
        <div className="space-y-0.5">
          {cashflow.items.filter(i => !i.excluded_from_total).map(item => {
            const isOpen = drill?.type === item.type;
            const amt = parseFloat(item.total);
            return (
              <div key={item.type}>
                <button
                  onClick={() => toggleDrill(item.type)}
                  className={`w-full flex items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors ${
                    isOpen ? "bg-muted" : "hover:bg-muted/50"
                  }`}
                >
                  <div className="w-2.5 h-2.5 rounded-sm shrink-0" style={{ backgroundColor: ALLOCATION_COLOR[item.type] ?? "#9ca3af" }} />
                  <span className="text-sm flex-1">{item.label}</span>
                  <span className="text-xs text-muted-foreground tabular-nums">{item.pct.toFixed(0)}%</span>
                  <span className="text-sm font-semibold tabular-nums w-28 text-right">{formatINR(amt)}</span>
                  {isOpen
                    ? <ChevronDown className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                    : <ChevronRight className="h-3.5 w-3.5 text-muted-foreground/40 shrink-0" />
                  }
                </button>

                {/* Inline transaction list */}
                {isOpen && (
                  <div className="ml-4 mt-1 mb-2 rounded-md border overflow-hidden">
                    {drill?.loading ? (
                      <div className="flex items-center justify-center py-4 text-muted-foreground text-xs gap-2">
                        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading…
                      </div>
                    ) : drill?.txns.length === 0 ? (
                      <p className="text-xs text-muted-foreground text-center py-4">No transactions.</p>
                    ) : (
                      <div className="overflow-x-auto">
                        <table className="w-full text-xs min-w-[420px]">
                          <tbody>
                            {drill.txns.map(t => {
                              const a = parseFloat(t.amount);
                              return (
                                <tr key={t.id} className="border-b last:border-0 hover:bg-muted/30">
                                  <td className="px-3 py-1.5 text-muted-foreground whitespace-nowrap w-20">
                                    {formatDate(t.txn_date)}
                                  </td>
                                  <td className="px-3 py-1.5 max-w-[260px] truncate text-muted-foreground">
                                    <BankBadgeInline accountId={t.account_id} />
                                  </td>
                                  <td className="px-3 py-1.5 max-w-xs">
                                    <span className="truncate block" title={t.description_raw}>
                                      {t.merchant_clean || t.description_raw.split("\n")[0].slice(0, 50)}
                                    </span>
                                  </td>
                                  <td className={`px-3 py-1.5 text-right font-mono font-medium whitespace-nowrap ${a < 0 ? "text-destructive" : "text-green-600"}`}>
                                    {a < 0 ? "−" : "+"}{formatINR(Math.abs(a))}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Net */}
        <div className="flex items-center justify-between pt-2 border-t text-sm">
          <span className="text-muted-foreground">Net (income − outflows)</span>
          <span className={`font-bold tabular-nums ${totalIn - totalOut >= 0 ? "text-green-600" : "text-destructive"}`}>
            {totalIn - totalOut >= 0 ? "+" : "−"}{formatINR(Math.abs(totalIn - totalOut))}
          </span>
        </div>

        {/* CC settlement row */}
        {cashflow.items.filter(i => i.excluded_from_total).map(item => (
          <div key={item.type} className="flex items-center gap-2 text-muted-foreground">
            <div className="w-2.5 h-2.5 rounded-sm shrink-0 border border-dashed border-muted-foreground/40" />
            <span className="text-xs flex-1">{item.label} <span className="italic">(settles card balance, not additive)</span></span>
            <span className="text-xs tabular-nums w-28 text-right">{formatINR(parseFloat(item.total))}</span>
          </div>
        ))}

        {cashflow.note && (
          <div className="flex items-start gap-1.5 text-[11px] text-muted-foreground bg-muted/40 rounded px-2.5 py-1.5">
            <Info className="h-3 w-3 mt-0.5 shrink-0" />
            {cashflow.note}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// Tiny inline component — just shows a bank color dot using the account_id cookie trick
// We can't look up holdings here (no server call), so we show a neutral indicator
function BankBadgeInline({ accountId }: { accountId: string }) {
  // Deterministic color from account UUID last char
  const colors = ["#f97316", "#0ea5e9", "#8b5cf6", "#10b981", "#ef4444", "#eab308"];
  const color = colors[parseInt(accountId.slice(-1), 16) % colors.length];
  return <span className="inline-block w-2 h-2 rounded-full mr-1 shrink-0" style={{ backgroundColor: color }} />;
}
