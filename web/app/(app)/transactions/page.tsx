import Link from "next/link";
import { getServerApi } from "@/lib/api/server";
import { TransactionList } from "@/components/transaction-list";
import { BankBadge } from "@/components/bank-badge";
import { SearchBar } from "./search-bar";
import { AddTransactionDialog } from "./add-transaction-dialog";
import { formatINR } from "@/lib/utils";

export const dynamic = "force-dynamic";

// ── Period helpers ────────────────────────────────────────────────────────────

type Period = "this_month" | "last_month" | "3m" | "6m" | "this_year";

const PERIODS: { value: Period | "all"; label: string }[] = [
  { value: "all",        label: "All time" },
  { value: "this_month", label: "This month" },
  { value: "last_month", label: "Last month" },
  { value: "3m",         label: "3 months" },
  { value: "6m",         label: "6 months" },
  { value: "this_year",  label: "This year" },
];

function periodToDates(period: string | undefined) {
  if (!period || period === "all") return {};
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const fmt = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const today = fmt(now);
  if (period === "this_month") return { from_date: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-01`, to_date: today };
  if (period === "last_month") {
    const first = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    const last  = new Date(now.getFullYear(), now.getMonth(), 0);
    return { from_date: fmt(first), to_date: fmt(last) };
  }
  if (period === "3m") { const d = new Date(now); d.setMonth(d.getMonth() - 3); return { from_date: fmt(d), to_date: today }; }
  if (period === "6m") { const d = new Date(now); d.setMonth(d.getMonth() - 6); return { from_date: fmt(d), to_date: today }; }
  if (period === "this_year") return { from_date: `${now.getFullYear()}-01-01`, to_date: today };
  return {};
}

function buildHref(base: Record<string, string | undefined>, overrides: Record<string, string | undefined>) {
  const merged = { ...base, ...overrides, page: overrides.page ?? "1" };
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(merged)) {
    if (v && v !== "all") q.set(k, v);
  }
  const qs = q.toString();
  return `/transactions${qs ? `?${qs}` : ""}`;
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default async function TransactionsPage({
  searchParams,
}: {
  searchParams: Promise<{ page?: string; txn_id?: string; search?: string; account_id?: string; period?: string; needs_review?: string }>;
}) {
  const params       = await searchParams;
  const page         = Number(params.page ?? 1);
  const txn_id       = params.txn_id;
  const search       = params.search;
  const account_id   = params.account_id;
  const period       = params.period;
  const needs_review = params.needs_review === "true";

  const { from_date, to_date } = periodToDates(period);

  let data: Awaited<ReturnType<typeof api.transactions.list>> = {
    items: [], total: 0, page: 1, page_size: 50,
  };
  let holdings: Awaited<ReturnType<typeof api.holdings.list>> = [];
  let usedCategories: string[] = [];
  let counterparties: { id: string; name: string }[] = [];

  const api = await getServerApi();
  try {
    [data, holdings, usedCategories, counterparties] = await Promise.all([
      api.transactions.list({ page, txn_id, search, account_id, from_date, to_date, page_size: 50, needs_review: needs_review || undefined }),
      api.holdings.list(true),
      api.categories.usedList(),
      api.counterparties.list(),
    ]);
  } catch {
    // API offline
  }

  // Rich account map: id → { nickname, institution, display (masked number) }
  const accountMap = Object.fromEntries(
    holdings.map(h => {
      const m     = h.metadata as Record<string, unknown>;
      const acct  = m?.account_number as string | undefined;
      const last4 = m?.last4 as string | undefined;
      const display = acct ? `••••${acct.slice(-4)}` : last4 ? `••••${last4}` : null;
      return [h.id, { nickname: h.nickname, institution: h.institution, display }];
    })
  );

  const totalPages = Math.ceil(data.total / data.page_size);
  const base = { account_id, period, search, needs_review: needs_review ? "true" : undefined };

  // Summary totals for current filter
  const totalSpend  = data.items.reduce((s, t) => { const a = parseFloat(t.amount); return a < 0 ? s + Math.abs(a) : s; }, 0);
  const totalIncome = data.items.reduce((s, t) => { const a = parseFloat(t.amount); return a > 0 && t.txn_type !== "cc_payment" ? s + a : s; }, 0);

  // Build export URL with current filters
  const exportParams = new URLSearchParams();
  if (account_id) exportParams.set("account_id", account_id);
  if (from_date)  exportParams.set("from_date", from_date);
  if (to_date)    exportParams.set("to_date", to_date);
  if (search)     exportParams.set("search", search);
  if (needs_review) exportParams.set("needs_review", "true");
  const exportUrl = `/api/v1/transactions/export?${exportParams}`;

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Transactions</h1>
          <p className="text-muted-foreground text-sm">
            {data.total.toLocaleString("en-IN")} transactions
            {period && period !== "all" && from_date && to_date && (
              <span className="ml-1">· {from_date} → {to_date}</span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <AddTransactionDialog holdings={holdings} defaultAccountId={account_id} />
          <a
            href={exportUrl}
            download
            className="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-xs font-medium hover:bg-muted transition-colors"
          >
            ↓ Export CSV
          </a>
        </div>
      </div>

      {/* Search bar */}
      <SearchBar defaultValue={search} base={base} />

      {/* Period + review chips */}
      <div className="flex gap-2 overflow-x-auto pb-1 scrollbar-none">
        {PERIODS.map(p => (
          <Link
            key={p.value}
            href={buildHref({ ...base, needs_review: undefined }, { period: p.value === "all" ? undefined : p.value })}
            className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
              !needs_review && ((p.value === "all" && !period) || period === p.value)
                ? "bg-primary text-primary-foreground border-primary"
                : "bg-background hover:bg-muted border-input"
            }`}
          >
            {p.label}
          </Link>
        ))}
        <Link
          href={buildHref({ account_id, period, search }, { needs_review: needs_review ? undefined : "true" })}
          className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
            needs_review
              ? "bg-amber-500 text-white border-amber-500"
              : "bg-background hover:bg-muted border-input text-amber-600 dark:text-amber-400"
          }`}
        >
          ⚑ Needs review
        </Link>
      </div>

      {/* Account chips — only types that can have transactions */}
      {(() => {
        const txnAccounts = holdings.filter(h =>
          ["savings_account", "current_account", "credit_card"].includes(h.holding_type)
        );
        return txnAccounts.length > 0 && (
          <div className="flex gap-2 overflow-x-auto pb-1 scrollbar-none">
            <Link
              href={buildHref(base, { account_id: undefined })}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
                !account_id ? "bg-primary text-primary-foreground border-primary" : "bg-background hover:bg-muted border-input"
              }`}
            >
              All accounts
            </Link>
            {txnAccounts.map(h => (
              <Link
                key={h.id}
                href={buildHref(base, { account_id: h.id })}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
                  account_id === h.id ? "bg-primary text-primary-foreground border-primary" : "bg-background hover:bg-muted border-input"
                }`}
              >
                <BankBadge institution={h.institution} className="scale-90" />
                {accountMap[h.id]?.display ?? h.nickname}
              </Link>
            ))}
          </div>
        );
      })()}

      {/* Summary totals for current page — explicitly scoped to "this page",
          not the full filter, since they're computed from data.items only */}
      {data.items.length > 0 && (
        <div className="flex gap-4 text-sm text-muted-foreground">
          <span>Showing {data.items.length} of {data.total}</span>
          {totalSpend > 0 && (
            <span className="text-destructive font-medium">{formatINR(totalSpend)} spent this page</span>
          )}
          {totalIncome > 0 && (
            <span className="text-green-600 dark:text-green-400 font-medium">{formatINR(totalIncome)} received this page</span>
          )}
        </div>
      )}

      {/* Transaction list — mobile cards + desktop table, both with expand-on-click */}
      <TransactionList
        transactions={data.items}
        accountMap={accountMap}
        usedCategories={usedCategories}
        counterparties={counterparties}
        holdings={holdings}
      />

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            Page {page} of {totalPages} · {data.total.toLocaleString("en-IN")} total
          </span>
          <div className="flex gap-2">
            {page > 1 && (
              <Link href={buildHref(base, { page: String(page - 1) })} className="px-3 py-1 rounded border hover:bg-muted">
                ← Prev
              </Link>
            )}
            {page < totalPages && (
              <Link href={buildHref(base, { page: String(page + 1) })} className="px-3 py-1 rounded border hover:bg-muted">
                Next →
              </Link>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
