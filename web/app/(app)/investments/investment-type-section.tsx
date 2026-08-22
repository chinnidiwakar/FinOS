import Image from "next/image";
import type { LucideIcon } from "lucide-react";
import { Plus, Info } from "lucide-react";
import { getServerApi } from "@/lib/api/server";
import { type Holding } from "@/lib/api";
import { AddHoldingDialog } from "@/components/holdings/add-holding-dialog";
import { EditHoldingDialog } from "@/components/holdings/edit-holding-dialog";
import { UpdateBalanceDialog } from "@/components/holdings/update-balance-dialog";
import { DeleteHoldingButton } from "@/components/holdings/delete-holding-button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { resolveBank, bankLogoSrc } from "@/lib/banks";
import { formatINR, formatDate } from "@/lib/utils";

interface Props {
  holdingType: string;
  label: string;
  icon: LucideIcon;
  description: string;
  /** Conversational-sync or auto-pricing hint shown above the list. */
  syncHint?: string;
}

function HoldingSummaryCard({ h }: { h: Holding }) {
  const balance  = h.current_balance ? parseFloat(h.current_balance) : null;
  const meta     = h.metadata as Record<string, unknown>;
  const logoSrc  = bankLogoSrc(resolveBank(h.institution));
  const grams    = meta?.quantity_grams as number | undefined;
  const purity   = meta?.purity as string | undefined;
  const formType = meta?.form as string | undefined;
  const acctNum  = meta?.account_number as string | undefined;
  const opening  = meta?.opening_date as string | undefined;
  const detail   = [
    grams ? `${grams}g` : null,
    purity,
    formType,
    acctNum ? `•••• ${String(acctNum).slice(-4)}` : null,
    opening ? `opened ${formatDate(opening)}` : null,
  ].filter(Boolean).join(" · ");

  return (
    <Card className={!h.is_active ? "opacity-60" : ""}>
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-3 min-w-0">
            {logoSrc && (
              <span className="flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-white ring-1 ring-black/5">
                <Image src={logoSrc} alt={h.institution ?? ""} width={36} height={36} unoptimized className="size-7 object-contain" />
              </span>
            )}
            <div className="min-w-0">
              <CardTitle className="truncate text-base">{h.nickname}</CardTitle>
              {h.institution && <p className="text-xs text-muted-foreground truncate">{h.institution}</p>}
            </div>
          </div>
          <div className="flex items-center gap-0.5 shrink-0">
            <UpdateBalanceDialog holding={h} alwaysVisible />
            <EditHoldingDialog holding={h} alwaysVisible />
            <DeleteHoldingButton holding={h} alwaysVisible />
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-1">
        {balance !== null ? (
          <div>
            <p className="text-xl font-bold tabular-nums">{formatINR(balance)}</p>
            {h.balance_as_of && <p className="text-xs text-muted-foreground">as of {formatDate(h.balance_as_of)}</p>}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground italic">No balance yet — use &quot;Update Balance&quot;</p>
        )}
        {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
      </CardContent>
    </Card>
  );
}

export async function InvestmentTypeSection({ holdingType, label, icon: Icon, description, syncHint }: Props) {
  let all: Holding[] = [];
  const api = await getServerApi();
  try {
    all = await api.holdings.list();
  } catch {
    // API not reachable
  }
  const holdings = all.filter(h => h.holding_type === holdingType);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight flex items-center gap-2"><Icon className="h-6 w-6" />{label}</h1>
          <p className="text-muted-foreground text-sm">{description}</p>
        </div>
        <AddHoldingDialog
          lockedType={holdingType}
          title={`Add ${label}`}
          trigger={<Button size="sm"><Plus className="h-4 w-4" />Add {label}</Button>}
        />
      </div>

      {syncHint && (
        <div className="flex items-start gap-1.5 text-xs text-muted-foreground bg-muted/40 rounded-md px-3 py-2">
          <Info className="h-3.5 w-3.5 mt-0.5 shrink-0" />
          <span>{syncHint}</span>
        </div>
      )}

      {holdings.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 gap-3 text-muted-foreground">
            <Icon className="h-10 w-10 opacity-30" />
            <p className="text-sm">No {label} accounts yet. Add your first one to get started.</p>
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {holdings.map(h => <HoldingSummaryCard key={h.id} h={h} />)}
        </div>
      )}
    </div>
  );
}
