"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, XCircle } from "lucide-react";
import { api, type RecurringTransaction } from "@/lib/api";
import { CATEGORIES } from "@/components/category-edit";
import { formatINR } from "@/lib/utils";

interface Props {
  initial: RecurringTransaction[];
}

type RowState = "idle" | "picking" | "saving" | "confirmed" | "dismissed";

const CADENCE_LABEL: Record<string, string> = {
  mandate:   "Mandate",
  monthly:   "Monthly",
  quarterly: "Quarterly",
  annual:    "Annual",
};

const CADENCE_COLOR: Record<string, string> = {
  mandate:   "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800",
  monthly:   "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800",
  quarterly: "bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/40 dark:text-purple-300 dark:border-purple-800",
  annual:    "bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-950/40 dark:text-orange-300 dark:border-orange-800",
};

function formatNextDate(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function RecurringPanel({ initial }: Props) {
  const router = useRouter();
  const [rows, setRows] = useState(
    initial.map(r => ({ ...r, state: "idle" as RowState, pickedCat: "" }))
  );

  async function createRuleAndApply(merchantKey: string, category: string) {
    await api.categories.createRule({
      pattern:       merchantKey,
      pattern_type:  "contains",
      category,
      priority:      95,
      is_active:     true,
      merchant_clean: null,
      subcategory:   null,
    });
    await api.categories.apply(false);
    router.refresh();
  }

  async function handleConfirm(i: number) {
    const row = rows[i];
    setRows(r => r.map((x, j) => j === i ? { ...x, state: "saving" } : x));
    await createRuleAndApply(row.merchant, "Subscription");
    setRows(r => r.map((x, j) => j === i ? { ...x, state: "confirmed" } : x));
  }

  async function handleDismiss(i: number) {
    const row = rows[i];
    const cat = row.pickedCat || "Transfer";
    setRows(r => r.map((x, j) => j === i ? { ...x, state: "saving" } : x));
    await createRuleAndApply(row.merchant, cat);
    setRows(r => r.filter((_, j) => j !== i));
  }

  const visible = rows.filter(r => r.state !== "dismissed");
  if (visible.length === 0) return null;

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm min-w-[560px]">
        <thead>
          <tr className="border-b bg-muted/40">
            <th className="px-4 py-2.5 text-left font-medium text-muted-foreground">Merchant</th>
            <th className="px-4 py-2.5 text-left font-medium text-muted-foreground w-28">Cadence</th>
            <th className="px-4 py-2.5 text-center font-medium text-muted-foreground w-16">Mo.</th>
            <th className="px-4 py-2.5 text-right font-medium text-muted-foreground w-32">Typical</th>
            <th className="px-4 py-2.5 text-right font-medium text-muted-foreground w-24">Next ~</th>
            <th className="px-4 py-2.5 text-right font-medium text-muted-foreground w-52">Validate</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => {
            if (row.state === "dismissed") return null;
            const isBusy = row.state === "saving";
            return (
              <tr key={`${row.merchant}-${i}`} className="border-b last:border-0 hover:bg-muted/20">
                <td className="px-4 py-2.5">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="font-medium">{row.merchant}</span>
                    {row.amount_varies && (
                      <span className="text-[10px] text-yellow-600 border border-yellow-200 bg-yellow-50 rounded px-1 dark:bg-yellow-950/40 dark:text-yellow-300 dark:border-yellow-800">varies</span>
                    )}
                    {row.confidence === "medium" && (
                      <span className="text-[10px] text-muted-foreground border rounded px-1">~</span>
                    )}
                    {row.state === "confirmed" && (
                      <span className="text-xs text-rose-600 font-medium">Subscription ✓</span>
                    )}
                  </div>
                </td>
                <td className="px-4 py-2.5">
                  <span className={`text-xs border rounded px-1.5 py-0.5 font-medium ${CADENCE_COLOR[row.cadence] ?? ""}`}>
                    {CADENCE_LABEL[row.cadence] ?? row.cadence}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-center text-muted-foreground">{row.months_seen}</td>
                <td className="px-4 py-2.5 text-right tabular-nums text-destructive font-medium">
                  {formatINR(row.typical_amount)}
                </td>
                <td className="px-4 py-2.5 text-right text-xs text-muted-foreground">
                  {formatNextDate(row.next_expected)}
                </td>
                <td className="px-4 py-2.5">
                  {row.state === "confirmed" ? (
                    <span className="text-xs text-muted-foreground">Saved as Subscription</span>
                  ) : row.state === "picking" ? (
                    <div className="flex items-center gap-1 justify-end flex-wrap">
                      <select
                        className="text-xs rounded border border-input bg-background px-2 py-1 focus:outline-none focus:ring-1 focus:ring-ring"
                        value={row.pickedCat}
                        onChange={e => setRows(r => r.map((x, j) => j === i ? { ...x, pickedCat: e.target.value } : x))}
                      >
                        <option value="">Pick category…</option>
                        {CATEGORIES.filter(c => c !== "Subscription").map(c => (
                          <option key={c} value={c}>{c}</option>
                        ))}
                      </select>
                      <button
                        onClick={() => handleDismiss(i)}
                        disabled={!row.pickedCat || isBusy}
                        className="text-xs px-2 py-1 rounded bg-destructive/10 text-destructive hover:bg-destructive/20 disabled:opacity-40"
                      >
                        {isBusy ? "Saving…" : "Apply"}
                      </button>
                      <button
                        onClick={() => setRows(r => r.map((x, j) => j === i ? { ...x, state: "idle" } : x))}
                        className="text-xs text-muted-foreground hover:text-foreground"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-1.5 justify-end">
                      <button
                        onClick={() => handleConfirm(i)}
                        disabled={isBusy}
                        className="flex items-center gap-1 text-xs px-2 py-1 rounded bg-rose-50 text-rose-600 border border-rose-200 hover:bg-rose-100 disabled:opacity-40 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800 dark:hover:bg-rose-950/70"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Subscription
                      </button>
                      <button
                        onClick={() => setRows(r => r.map((x, j) => j === i ? { ...x, state: "picking" } : x))}
                        disabled={isBusy}
                        className="flex items-center gap-1 text-xs px-2 py-1 rounded bg-muted text-muted-foreground border border-input hover:bg-accent disabled:opacity-40"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Not this
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
