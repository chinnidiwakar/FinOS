import Image from "next/image";
import { getServerApi } from "@/lib/api/server";
import { type Holding, type UnknownAccount } from "@/lib/api";
import { AddHoldingDialog } from "@/components/holdings/add-holding-dialog";
import { ReconcileButton } from "@/components/holdings/reconcile-button";
import { EditHoldingDialog } from "@/components/holdings/edit-holding-dialog";
import { UpdateBalanceDialog } from "@/components/holdings/update-balance-dialog";
import { DeleteHoldingButton } from "@/components/holdings/delete-holding-button";
import { SuggestedAccountsCard } from "./suggested-accounts-card";
import { MANUALLY_VALUED_TYPES } from "@/lib/holding-types";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Building2, CreditCard, Wallet } from "lucide-react";
import { resolveBank, bankLogoSrc } from "@/lib/banks";
import { formatINR, formatDate } from "@/lib/utils";

export const dynamic = "force-dynamic";

// PPF/NPS/Gold/stocks/MFs live on their own /investments/{type} pages now —
// only plain bank-account types ever reach this page (accounts_only=true).
const TYPE_ICONS: Record<string, React.ReactNode> = {
  savings_account: <Building2 className="h-4 w-4" />,
  current_account: <Building2 className="h-4 w-4" />,
  credit_card:     <CreditCard className="h-4 w-4" />,
  wallet:          <Wallet className="h-4 w-4" />,
};

function typeLabel(t: string) {
  return t.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

/** Brand-logo avatar for a holding; falls back to its account-type icon. */
function AccountAvatar({ h }: { h: Holding }) {
  const logoSrc = bankLogoSrc(resolveBank(h.institution));
  if (logoSrc) {
    return (
      <span className="flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-white ring-1 ring-black/5">
        <Image
          src={logoSrc}
          alt={h.institution ?? ""}
          width={36}
          height={36}
          unoptimized
          className="size-7 object-contain"
        />
      </span>
    );
  }
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
      {TYPE_ICONS[h.holding_type] ?? <Building2 className="h-4 w-4" />}
    </span>
  );
}

function UtilizationBar({ balance, limit }: { balance: number; limit: number }) {
  const pct = Math.min((balance / limit) * 100, 100);
  const color = pct > 80 ? "bg-destructive" : pct > 50 ? "bg-yellow-500" : "bg-green-500";
  return (
    <div>
      <div className="flex justify-between text-xs text-muted-foreground mb-0.5">
        <span>{pct.toFixed(1)}% utilized</span>
        <span>Limit {formatINR(limit)}</span>
      </div>
      <div className="h-1.5 rounded-full bg-muted overflow-hidden">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

const BANK_TYPES = new Set(["savings_account", "current_account"]);

// Section order mirrors ACCOUNT_TYPES in api/repos/holdings.py.
const GROUPS: { label: string; types: string[] }[] = [
  { label: "Bank Accounts", types: ["savings_account", "current_account"] },
  { label: "Credit Cards", types: ["credit_card"] },
  { label: "Wallets", types: ["wallet"] },
  { label: "Fixed Deposits", types: ["fd"] },
  { label: "Other", types: ["other"] },
];

function groupTotal(holdings: Holding[]): number {
  return holdings.reduce((sum, h) => sum + (h.current_balance ? parseFloat(h.current_balance) : 0), 0);
}

function HoldingCard({ h }: { h: Holding }) {
  const balance   = h.current_balance ? parseFloat(h.current_balance) : null;
  const isCC      = h.holding_type === "credit_card";
  const isBank    = BANK_TYPES.has(h.holding_type);
  const isFD      = h.holding_type === "fd";
  const meta      = h.metadata as Record<string, unknown>;
  // Bank fields
  const acctNum   = meta?.account_number as string | undefined;
  const ifsc      = meta?.ifsc_code as string | undefined;
  // CC fields
  const last4     = meta?.last4 as string | undefined;
  const limit     = meta?.credit_limit as number | undefined;
  const stmtDay   = meta?.statement_day as number | undefined;
  const dueDays   = meta?.due_days_after_statement as number | undefined;
  // FD fields
  const principal = meta?.principal_amount as number | undefined;
  const rate      = meta?.interest_rate as number | undefined;
  const maturity  = meta?.maturity_date as string | undefined;

  return (
    <Card className={`group relative ${!h.is_active ? "opacity-60" : ""}`}>
      {/* Action buttons — appear on hover */}
      <div className="absolute top-3 right-3 flex items-center">
        {MANUALLY_VALUED_TYPES.has(h.holding_type) && <UpdateBalanceDialog holding={h} />}
        <EditHoldingDialog holding={h} />
        <DeleteHoldingButton holding={h} />
      </div>

      <CardHeader className="pb-2 pr-24">
        <div className="flex items-start gap-3">
          <AccountAvatar h={h} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs text-muted-foreground">{typeLabel(h.holding_type)}</span>
              <Badge variant={h.is_asset ? "default" : "destructive"} className="shrink-0 text-xs">
                {h.is_asset ? "Asset" : "Liability"}
              </Badge>
            </div>
            <CardTitle className="mt-0.5 truncate text-base">
              {h.nickname}
              {last4 && <span className="text-sm font-normal text-muted-foreground ml-2">•••• {last4}</span>}
            </CardTitle>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-2">
        {/* Balance */}
        {balance !== null ? (
          <div>
            <p className="text-xs text-muted-foreground">{isCC ? "Outstanding" : "Balance"}</p>
            <p className={`text-xl font-bold tabular-nums ${isCC ? "text-destructive" : ""}`}>
              {formatINR(balance)}
            </p>
            {h.balance_as_of && (
              <p className="text-xs text-muted-foreground">as of {formatDate(h.balance_as_of)}</p>
            )}
          </div>
        ) : MANUALLY_VALUED_TYPES.has(h.holding_type) ? (
          <p className="text-sm text-muted-foreground italic">Use the wallet icon above to set a balance</p>
        ) : (
          <p className="text-sm text-muted-foreground italic">Upload a statement to see balance</p>
        )}

        {/* CC utilization bar */}
        {isCC && balance !== null && limit && (
          <UtilizationBar balance={balance} limit={limit} />
        )}

        {/* Bank account details */}
        {isBank && (acctNum || ifsc) && (
          <div className="space-y-0.5">
            {acctNum && (
              <p className="text-xs text-muted-foreground font-mono tracking-wider">
                •••• •••• {acctNum.slice(-4)}
              </p>
            )}
            {ifsc && (
              <p className="text-xs text-muted-foreground font-mono">{ifsc}</p>
            )}
          </div>
        )}

        {/* CC due date info */}
        {isCC && stmtDay && dueDays && (
          <p className="text-xs text-muted-foreground">
            Statement on day {stmtDay} · payment due {dueDays} days later
          </p>
        )}

        {/* FD details */}
        {isFD && (principal || rate || maturity) && (
          <div className="space-y-0.5">
            {(principal || rate) && (
              <p className="text-xs text-muted-foreground">
                {principal ? formatINR(principal) : null}
                {principal && rate ? " · " : null}
                {rate ? `${rate}% p.a.` : null}
              </p>
            )}
            {maturity && (
              <p className="text-xs text-muted-foreground">Matures {formatDate(maturity)}</p>
            )}
            {acctNum && (
              <p className="text-xs text-muted-foreground font-mono tracking-wider">
                •••• •••• {acctNum.slice(-4)}
              </p>
            )}
          </div>
        )}

        {/* Institution + currency */}
        <p className="text-xs text-muted-foreground">
          {h.institution ?? "—"} · {h.currency}
        </p>
      </CardContent>
    </Card>
  );
}

export default async function AccountsPage() {
  let holdings: Holding[] = [];
  let unknownAccounts: UnknownAccount[] = [];
  const api = await getServerApi();
  try {
    [holdings, unknownAccounts] = await Promise.all([
      api.holdings.list(true),
      api.ingest.unknownAccounts(),
    ]);
  } catch {
    // API not reachable
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Accounts</h1>
          <p className="text-muted-foreground text-sm">
            Manage your bank accounts, credit cards, wallets, and fixed deposits
          </p>
        </div>
        <div className="flex items-center gap-2">
          <ReconcileButton />
          <AddHoldingDialog />
        </div>
      </div>

      <SuggestedAccountsCard accounts={unknownAccounts} />

      {holdings.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 gap-3 text-muted-foreground">
            <Building2 className="h-10 w-10 opacity-30" />
            <p className="text-sm">No accounts yet. Add your first account to get started.</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-6">
          {GROUPS.map(({ label, types }) => {
            const items = holdings.filter(h => types.includes(h.holding_type));
            if (items.length === 0) return null;
            const total = groupTotal(items);
            const isLiabilityGroup = items.every(h => !h.is_asset);
            return (
              <Card key={label}>
                <CardHeader className="flex flex-row items-center justify-between pb-2">
                  <CardTitle className="text-sm font-semibold">{label}</CardTitle>
                  <span className={`text-sm font-semibold tabular-nums ${isLiabilityGroup ? "text-destructive" : ""}`}>
                    {formatINR(total)}
                  </span>
                </CardHeader>
                <CardContent>
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {items.map(h => <HoldingCard key={h.id} h={h} />)}
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
