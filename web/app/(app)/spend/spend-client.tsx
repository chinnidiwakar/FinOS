"use client";

import { useState, useCallback } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CategoryEdit } from "@/components/category-edit";
import { BankBadge } from "@/components/bank-badge";
import { FilterBar } from "@/components/ui/filter-bar";
import { getCategoryColor } from "@/lib/category-colors";
import { formatINR, formatDate } from "@/lib/utils";
import { api, type SpendSummary, type Transaction, type CategorySpend, type BreakdownRow } from "@/lib/api";
import { AlertCircle, HelpCircle, CheckCircle2, ChevronRight, X, ArrowUpDown, ArrowDownUp } from "lucide-react";

interface Props {
  summary: SpendSummary;
  month: string;
  reviewCount: number;
}

type Tab = "expenses" | "income" | "review";
type SortMode = "date" | "amount";

function ConfidenceIcon({ userSet, autoSet }: { userSet: boolean; autoSet: boolean }) {
  if (userSet)  return <CheckCircle2 className="h-3.5 w-3.5 text-green-500 shrink-0" />;
  if (autoSet)  return <HelpCircle   className="h-3.5 w-3.5 text-yellow-500 shrink-0" />;
  return         <AlertCircle className="h-3.5 w-3.5 text-destructive shrink-0" />;
}

function MomChip({ current, prev }: { current: string; prev: string }) {
  const cur = parseFloat(current);
  const prv = parseFloat(prev);
  if (prv === 0) return null;
  const pct = ((cur - prv) / prv) * 100;
  if (Math.abs(pct) < 1) return null;
  const up = pct > 0;
  return (
    <span className={`text-[10px] font-medium shrink-0 ${up ? "text-destructive" : "text-green-600"}`}>
      {up ? "▲" : "▼"}{Math.abs(pct).toFixed(0)}%
    </span>
  );
}

function TxnRow({ txn, holdings }: { txn: Transaction; holdings: Record<string, { nickname: string; institution: string | null }> }) {
  const amt = parseFloat(txn.amount);
  const acct = holdings[txn.account_id];
  return (
    <tr className="border-b last:border-0 hover:bg-muted/20">
      <td className="px-4 py-2 text-xs text-muted-foreground whitespace-nowrap">
        {formatDate(txn.txn_date)}
      </td>
      <td className="px-4 py-2 whitespace-nowrap">
        <div className="flex items-center gap-1.5">
          <BankBadge institution={acct?.institution ?? null} />
          <span className="text-xs text-muted-foreground truncate max-w-[80px]">{acct?.nickname ?? "—"}</span>
        </div>
      </td>
      <td className="px-4 py-2 max-w-xs">
        <p className="text-sm truncate" title={txn.description_raw}>{txn.description_raw}</p>
        {txn.observation_count > 1 && (
          <span
            className="text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600 border border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800"
            title={`Same transaction seen from ${txn.observation_count} sources (e.g. SMS + bank statement) — stored as one row`}
          >
            🔗 Matched from {txn.observation_count} sources
          </span>
        )}
      </td>
      <td className="px-4 py-2">
        <div className="flex items-center gap-1.5">
          <ConfidenceIcon
            userSet={!!txn.user_category}
            autoSet={!!txn.category && !txn.user_category}
          />
          <CategoryEdit txnId={txn.id} category={txn.category} userCategory={txn.user_category} />
        </div>
      </td>
      <td className={`px-4 py-2 text-right font-mono text-sm font-medium ${amt < 0 ? "text-destructive" : amt === 0 ? "text-muted-foreground" : "text-green-600"}`}>
        {amt < 0 ? "−" : amt > 0 ? "+" : ""}{formatINR(amt)}
      </td>
    </tr>
  );
}

function CategoryRow({ cat, color, selected, onClick, maxAmount }: {
  cat: CategorySpend; color: string; selected: boolean; onClick: () => void; maxAmount: number;
}) {
  const amount  = parseFloat(cat.total);
  const barPct  = maxAmount > 0 ? (amount / maxAmount) * 100 : 0;
  const hasUnconfirmed = cat.user_set_count < cat.txn_count;

  return (
    <button
      onClick={onClick}
      className={`w-full group flex items-center gap-3 px-3 py-3 rounded-lg text-left transition-colors ${
        selected ? "bg-accent" : "hover:bg-muted/40"
      }`}
    >
      <div className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: color }} />
      <div className="flex-1 min-w-0">
        <div className="flex items-center justify-between gap-3 mb-1.5">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-sm font-medium truncate">{cat.category}</span>
            {hasUnconfirmed && (
              <span className="text-[10px] text-yellow-600 shrink-0">●</span>
            )}
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <MomChip current={cat.total} prev={cat.prev_total} />
            <span className="text-sm font-semibold tabular-nums">{formatINR(amount)}</span>
            <span className="text-xs text-muted-foreground">{cat.pct.toFixed(0)}%</span>
          </div>
        </div>
        <div className="h-1.5 rounded-full bg-muted overflow-hidden">
          <div
            className="h-full rounded-full transition-all duration-300"
            style={{ width: `${barPct}%`, backgroundColor: color, opacity: selected ? 1 : 0.7 }}
          />
        </div>
      </div>
      <ChevronRight className={`h-3.5 w-3.5 shrink-0 transition-colors ${selected ? "text-foreground" : "text-muted-foreground/50 group-hover:text-muted-foreground"}`} />
    </button>
  );
}

function SubcategoryStrip({ rows }: { rows: BreakdownRow[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5 px-4 py-2 border-b bg-muted/30">
      {rows.map(r => (
        <span key={r.label} className="inline-flex items-center gap-1 text-xs bg-background border rounded px-2 py-0.5">
          <span className="font-medium">{r.label}</span>
          <span className="text-muted-foreground">{formatINR(parseFloat(r.total))}</span>
        </span>
      ))}
    </div>
  );
}

export function SpendClient({ summary, month, reviewCount }: Props) {
  const [tab, setTab]               = useState<Tab>("expenses");
  const [selected, setSelected]     = useState<string | null>(null);
  const [txns, setTxns]             = useState<Transaction[]>([]);
  const [loading, setLoading]       = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [confirmMsg, setConfirmMsg] = useState<string | null>(null);
  const [holdings, setHoldings]     = useState<Record<string, { nickname: string; institution: string | null }>>({});
  const [sortMode, setSortMode]     = useState<SortMode>("date");
  const [subcats, setSubcats]       = useState<BreakdownRow[]>([]);
  const [totalCount, setTotalCount] = useState(0);

  const loadTxns = useCallback(async (category: string | null, review: boolean, sort: SortMode = "date") => {
    setLoading(true);
    setSubcats([]);
    try {
      const [txnData, holdingData] = await Promise.all([
        api.spend.transactions({ month, category: category ?? undefined, review, sort, page_size: 100 }),
        api.holdings.list(true),
      ]);
      setTxns(txnData.items);
      setTotalCount(txnData.total);
      setHoldings(Object.fromEntries(holdingData.map((h) => [h.id, { nickname: h.nickname, institution: h.institution }])));

      // Load subcategory breakdown server-side (reconciles against full DB set, not the 100-row cap)
      if (category && !review) {
        const subs = await api.spend.breakdown({ month, group_by: "subcategory", category, limit: 10 });
        // Only show if there are meaningful subcategories (not all "Other")
        const meaningful = subs.filter(s => s.label !== "Other" && parseFloat(s.total) > 0);
        if (meaningful.length > 1) setSubcats(meaningful);
      }
    } finally {
      setLoading(false);
    }
  }, [month]);

  function selectCategory(cat: string) {
    if (selected === cat) { setSelected(null); setTxns([]); setSubcats([]); return; }
    setSelected(cat);
    setSortMode("date");
    loadTxns(cat, false, "date");
  }

  function openReview() {
    setTab("review");
    setSelected("__review__");
    setSortMode("date");
    loadTxns(null, true, "date");
  }

  async function toggleSort() {
    const next: SortMode = sortMode === "date" ? "amount" : "date";
    setSortMode(next);
    const isReview = selected === "__review__";
    await loadTxns(isReview ? null : selected, isReview, next);
  }

  async function confirmAll() {
    setConfirming(true);
    setConfirmMsg(null);
    try {
      const result = await api.spend.confirmAll(month);
      setConfirmMsg(`✓ Confirmed ${result.confirmed} transactions`);
      await loadTxns(null, true, sortMode);
    } finally {
      setConfirming(false);
    }
  }

  const activeCategories = tab === "expenses"
    ? summary.categories
    : tab === "income"
    ? summary.income_categories
    : [];

  const maxCatAmount = Math.max(...activeCategories.map(c => parseFloat(c.total)), 1);

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_1.4fr]">
      {/* Left: tabs + category list */}
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <FilterBar
            className="flex-1"
            options={["expenses", "income"] as const}
            selected={tab as "expenses" | "income"}
            label={(t) =>
              t === "expenses"
                ? `Expenses (${formatINR(parseFloat(summary.total_spend))})`
                : `Income (${formatINR(parseFloat(summary.total_income))})`
            }
            onSelect={(t) => { setTab(t); setSelected(null); setTxns([]); setSubcats([]); }}
          />
          {reviewCount > 0 && (
            <button
              onClick={openReview}
              className={`shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium flex items-center gap-1.5 transition-colors ${
                tab === "review"
                  ? "border-transparent bg-yellow-500 text-white"
                  : "border-yellow-500/40 text-yellow-600 hover:bg-yellow-500/10"
              }`}
            >
              <AlertCircle className="h-3.5 w-3.5" />
              Review {reviewCount}
            </button>
          )}
        </div>

        <div className="space-y-0.5">
          {activeCategories.map((cat) => (
            <CategoryRow
              key={cat.category}
              cat={cat}
              color={getCategoryColor(cat.category)}
              selected={selected === cat.category}
              maxAmount={maxCatAmount}
              onClick={() => selectCategory(cat.category)}
            />
          ))}
          {tab === "review" && (
            <p className="text-sm text-muted-foreground px-3 py-2">
              Showing {reviewCount} transactions needing your attention.
            </p>
          )}
          {activeCategories.length === 0 && tab !== "review" && (
            <p className="text-sm text-muted-foreground text-center py-8">
              No {tab} data for this month.
            </p>
          )}
        </div>
      </div>

      {/* Right: transaction drill-down */}
      <Card className="min-h-[400px]">
        <CardHeader className="pb-3 flex flex-row items-center justify-between">
          <CardTitle className="text-sm font-medium">
            {selected === "__review__"
              ? `Needs Review (${reviewCount})`
              : selected
              ? totalCount > txns.length
                ? `${selected} — showing ${txns.length} of ${totalCount}`
                : `${selected} — ${txns.length} transactions`
              : "Select a category to drill down"}
          </CardTitle>
          <div className="flex items-center gap-2">
            {selected && selected !== "__review__" && txns.length > 0 && (
              <button
                onClick={toggleSort}
                className="flex items-center gap-1 text-xs px-2 py-1 rounded border text-muted-foreground hover:bg-muted"
                title={sortMode === "date" ? "Sort by amount" : "Sort by date"}
              >
                {sortMode === "date"
                  ? <><ArrowUpDown className="h-3 w-3" /> By amount</>
                  : <><ArrowDownUp className="h-3 w-3" /> By date</>
                }
              </button>
            )}
            {selected === "__review__" && txns.some(t => t.category && !t.user_category) && (
              <div className="flex items-center gap-2">
                {confirmMsg && <span className="text-xs text-green-600">{confirmMsg}</span>}
                <button
                  onClick={confirmAll}
                  disabled={confirming}
                  className="text-xs px-2.5 py-1 rounded border border-green-300 bg-green-50 text-green-700 hover:bg-green-100 disabled:opacity-50 font-medium dark:bg-green-950/40 dark:text-green-300 dark:border-green-800 dark:hover:bg-green-950/70"
                >
                  {confirming ? "Confirming…" : "✓ Confirm All"}
                </button>
              </div>
            )}
            {selected && (
              <button onClick={() => { setSelected(null); setTxns([]); setSubcats([]); setConfirmMsg(null); }} className="text-muted-foreground hover:text-foreground">
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {!selected ? (
            <div className="flex flex-col items-center justify-center h-64 text-muted-foreground gap-2">
              <p className="text-sm">Click a category on the left to see its transactions.</p>
              {reviewCount > 0 && (
                <button onClick={openReview} className="text-xs text-yellow-600 underline">
                  Or open the Review tab to fix {reviewCount} unchecked transactions
                </button>
              )}
            </div>
          ) : loading ? (
            <div className="flex items-center justify-center h-64 text-muted-foreground text-sm">Loading…</div>
          ) : txns.length === 0 ? (
            <p className="text-sm text-muted-foreground text-center py-12">No transactions found.</p>
          ) : (
            <>
              <SubcategoryStrip rows={subcats} />
              <div className="overflow-auto max-h-[520px]">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm min-w-[500px]">
                    <thead className="sticky top-0 bg-muted/80 backdrop-blur-sm">
                      <tr className="border-b">
                        <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground">Date</th>
                        <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground">Account</th>
                        <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground">Description</th>
                        <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground">Category</th>
                        <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {txns.map((t) => (
                        <TxnRow key={t.id} txn={t} holdings={holdings} />
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
