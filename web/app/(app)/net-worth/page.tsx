import Link from "next/link";
import { getServerApi } from "@/lib/api/server";
import type { Bill, Holding } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { BankBadge } from "@/components/bank-badge";
import { NetWorthChart } from "@/components/net-worth-chart";
import { ApiOfflineNotice } from "@/components/api-offline-notice";
import { formatINR, formatINRSigned, formatDate, formatRelativeTime } from "@/lib/utils";
import { Wallet, CreditCard, Landmark, Boxes } from "lucide-react";
import type { LucideIcon } from "lucide-react";

export const dynamic = "force-dynamic";

function AccountGroup({ icon: Icon, label, children }: { icon: LucideIcon; label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="flex items-center gap-2 mb-2 px-4">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" />
        <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{label}</p>
      </div>
      <div className="space-y-0">{children}</div>
    </div>
  );
}

export default async function NetWorthPage() {
  const api = await getServerApi();
  let summary;
  let bills: Bill[] = [];
  let netWorthHistory: Awaited<ReturnType<typeof api.investments.netWorthHistory>> = [];
  try {
    [summary, bills, netWorthHistory] = await Promise.all([
      api.dashboard.summary(),
      api.bills.list().catch(() => []),
      api.investments.netWorthHistory(),
    ]);
  } catch {
    return <ApiOfflineNotice />;
  }

  // Every active holding, partitioned into four non-overlapping buckets that
  // sum exactly to net worth — FD gets its own bucket here (not folded into
  // Investments) to avoid double-listing the same money on one screen.
  // See docs/ctx/investments.md "Page scope" for the full definition.
  const bankAccounts  = summary.accounts.filter(a => a.holding_type === "savings_account" || a.holding_type === "current_account");
  const fixedDeposits = summary.accounts.filter(a => a.holding_type === "fd");
  const otherAccounts = summary.accounts.filter(a => a.holding_type === "other");
  const creditCards   = summary.accounts.filter(a => a.holding_type === "credit_card");

  const totalBank         = bankAccounts.reduce((s, a) => s + (a.current_balance ? parseFloat(a.current_balance) : 0), 0);
  const totalFD           = fixedDeposits.reduce((s, a) => s + (a.current_balance ? parseFloat(a.current_balance) : 0), 0);
  const totalOther        = otherAccounts.reduce((s, a) => s + (a.current_balance ? parseFloat(a.current_balance) : 0), 0);
  const totalOutstanding  = creditCards.reduce((s, a) => s + (a.current_balance ? parseFloat(a.current_balance) : 0), 0);
  // Pure investment types (stocks/MFs/ETFs/US stocks/PPF/NPS/Gold/EPF) — comes
  // from the backend and deliberately excludes FD (shown separately above),
  // so it can't drift from /investments' own totals.
  const totalInvestments = parseFloat(summary.total_investments);
  // "Your money" net worth: gross minus money held for others, plus money owed
  // to you. Falls back to gross when the additive field is absent.
  const grossNetWorth     = parseFloat(summary.net_worth);
  const netWorth          = parseFloat(summary.net_worth_own ?? summary.net_worth);
  const counterpartyPayable    = parseFloat(summary.counterparty_payable ?? "0");
  const counterpartyReceivable = parseFloat(summary.counterparty_receivable ?? "0");

  // A card's last statement balance stays on the holding until the next
  // statement arrives — paying it off doesn't write a new (lower) snapshot.
  // Only flag it red while that statement's bill is still actually open.
  const accountsWithOpenBill = new Set(
    bills
      .filter((b) => b.display_status !== "paid" && b.display_status !== "dismissed" && b.account_id)
      .map((b) => b.account_id)
  );

  // Most recently paid bill per account, for the CC "last paid" line — same
  // already-fetched `bills` array, so this can't drift from it.
  const lastPaidByAccount = new Map<string, Bill>();
  for (const b of bills) {
    if (b.display_status !== "paid" || !b.account_id || !b.paid_at) continue;
    const existing = lastPaidByAccount.get(b.account_id);
    if (!existing || b.paid_at > existing.paid_at!) lastPaidByAccount.set(b.account_id, b);
  }

  function AccountRow({ a, isCC }: { a: Holding; isCC: boolean }) {
    const m        = a.metadata as Record<string, unknown>;
    const acct     = m?.account_number as string | undefined;
    const last4    = m?.last4 as string | undefined;
    const masked   = acct ? `•••• ${acct.slice(-4)}` : last4 ? `•••• ${last4}` : null;
    const bal      = a.current_balance ? parseFloat(a.current_balance) : null;
    const owed     = isCC && accountsWithOpenBill.has(a.id);
    const lastPaid = isCC ? lastPaidByAccount.get(a.id) : undefined;
    return (
      <div className="flex items-center justify-between py-3 px-4 hover:bg-muted/30 transition-colors rounded-lg">
        <div className="flex items-center gap-3 min-w-0">
          <BankBadge institution={a.institution} />
          <div className="min-w-0">
            <p className="text-sm font-medium truncate">{a.nickname}</p>
            {masked && <p className="text-xs text-muted-foreground font-mono">{masked}</p>}
          </div>
        </div>
        <div className="text-right shrink-0 ml-4">
          {bal !== null ? (
            <>
              <p className={`text-sm font-bold tabular-nums ${owed ? "text-destructive" : ""}`}>
                {formatINR(bal)}
              </p>
              {a.balance_as_of && (
                <p className="text-xs text-muted-foreground">{formatDate(a.balance_as_of)}</p>
              )}
              {lastPaid && (
                <p className="text-xs text-green-600">
                  Paid {formatINR(parseFloat(lastPaid.amount_due))} · {formatDate(lastPaid.paid_at!)}
                </p>
              )}
            </>
          ) : (
            <a href="/upload" className="text-xs text-primary hover:underline">
              Upload →
            </a>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight">Net Worth</h1>
        <p className="text-muted-foreground text-sm">
          Every account and investment, in one place — assets minus liabilities.
        </p>
      </div>

      {/* Headline + breakdown chips + trend */}
      <Card>
        <CardContent className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-4 mb-5 pb-4 border-b">
            <div>
              <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Your Net Worth</p>
              <p className="text-2xl font-bold mt-0.5">{formatINRSigned(netWorth)}</p>
              {(counterpartyPayable !== 0 || counterpartyReceivable !== 0) && (
                <p className="text-xs text-muted-foreground mt-0.5">
                  Gross {formatINRSigned(grossNetWorth)}
                  {counterpartyPayable !== 0 && ` · −${formatINR(counterpartyPayable)} held for others`}
                  {counterpartyReceivable !== 0 && ` · +${formatINR(counterpartyReceivable)} owed to you`}
                </p>
              )}
              {summary.net_worth_synced_at && (
                <p className="text-xs text-muted-foreground mt-0.5">Updated {formatRelativeTime(summary.net_worth_synced_at)}</p>
              )}
            </div>
            <div className="flex flex-wrap gap-6 text-right">
              {totalBank > 0 && (
                <div>
                  <p className="text-xs text-muted-foreground">Bank Accounts</p>
                  <p className="text-sm font-semibold text-green-600">{formatINR(totalBank)}</p>
                </div>
              )}
              {totalFD > 0 && (
                <div>
                  <p className="text-xs text-muted-foreground">Fixed Deposits</p>
                  <p className="text-sm font-semibold text-green-600">{formatINR(totalFD)}</p>
                </div>
              )}
              {totalInvestments > 0 && (
                <Link href="/investments">
                  <p className="text-xs text-muted-foreground">Investments</p>
                  <p className="text-sm font-semibold text-green-600">{formatINR(totalInvestments)}</p>
                </Link>
              )}
              {totalOther > 0 && (
                <div>
                  <p className="text-xs text-muted-foreground">Other</p>
                  <p className="text-sm font-semibold text-green-600">{formatINR(totalOther)}</p>
                </div>
              )}
              {totalOutstanding > 0 && (
                <div>
                  <p className="text-xs text-muted-foreground">Outstanding</p>
                  <p className="text-sm font-semibold text-destructive">{formatINR(totalOutstanding)}</p>
                </div>
              )}
            </div>
          </div>

          <NetWorthChart data={netWorthHistory} />
        </CardContent>
      </Card>

      {/* Account groups */}
      <div className="grid gap-6 md:grid-cols-2">
        {bankAccounts.length > 0 && (
          <AccountGroup icon={Wallet} label="Bank Accounts">
            {bankAccounts.map(a => <AccountRow key={a.id} a={a} isCC={false} />)}
          </AccountGroup>
        )}
        {fixedDeposits.length > 0 && (
          <AccountGroup icon={Landmark} label="Fixed Deposits">
            {fixedDeposits.map(a => <AccountRow key={a.id} a={a} isCC={false} />)}
          </AccountGroup>
        )}
        {creditCards.length > 0 && (
          <AccountGroup icon={CreditCard} label="Credit Cards">
            {creditCards.map(a => <AccountRow key={a.id} a={a} isCC />)}
          </AccountGroup>
        )}
        {otherAccounts.length > 0 && (
          <AccountGroup icon={Boxes} label="Other">
            {otherAccounts.map(a => <AccountRow key={a.id} a={a} isCC={false} />)}
          </AccountGroup>
        )}
      </div>
    </div>
  );
}
