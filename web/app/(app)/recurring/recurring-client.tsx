"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, XCircle, EyeOff, RefreshCw, Sparkles } from "lucide-react";
import { api, type RecurringList, type RecurringSeries, type RecurringStatus } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatINR, formatDate } from "@/lib/utils";

const CADENCE_LABEL: Record<string, string> = {
  mandate: "Mandate", monthly: "Monthly", quarterly: "Quarterly",
  annual: "Annual", irregular: "Irregular",
};
const CADENCE_COLOR: Record<string, string> = {
  mandate:   "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300",
  monthly:   "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/40 dark:text-blue-300",
  quarterly: "bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/40 dark:text-purple-300",
  annual:    "bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-950/40 dark:text-orange-300",
  irregular: "bg-muted text-muted-foreground border-input",
};
function Badge({ children, cls }: { children: React.ReactNode; cls: string }) {
  return <span className={`text-[10px] border rounded px-1.5 py-0.5 font-medium ${cls}`}>{children}</span>;
}

function SeriesMeta({ s }: { s: RecurringSeries }) {
  return (
    <div className="flex items-center gap-1.5 flex-wrap text-xs text-muted-foreground">
      <Badge cls={CADENCE_COLOR[s.cadence] ?? "border-input"}>{CADENCE_LABEL[s.cadence] ?? s.cadence}</Badge>
      <span>seen {s.occurrences}× / {s.months_seen}mo</span>
      {s.amount_varies && <span className="text-yellow-600">· varies</span>}
      {s.next_expected && <span>· next ~{formatDate(s.next_expected)}</span>}
    </div>
  );
}

export function RecurringClient({ initial }: { initial: RecurringList }) {
  const router = useRouter();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function verdict(id: string, status: RecurringStatus) {
    setBusyId(id);
    try {
      await api.recurring.patch(id, status);
      router.refresh();
    } finally {
      setBusyId(null);
    }
  }

  async function sync() {
    setSyncing(true);
    setNote(null);
    try {
      const r = await api.recurring.sync(true);
      setNote(
        `Detected ${r.detected} series (${r.high} high · ${r.medium} likely · ${r.uncertain} uncertain)` +
        (r.adjudicated ? ` · ${r.adjudicated} judged by AI` : "")
      );
      router.refresh();
    } catch (e) {
      setNote(`Sync failed: ${e instanceof Error ? e.message : "unknown error"}`);
    } finally {
      setSyncing(false);
    }
  }

  const { active, candidates } = initial;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-muted-foreground">{note}</p>
        <button
          onClick={sync}
          disabled={syncing}
          className="flex items-center gap-1.5 text-sm px-3 py-1.5 rounded border hover:bg-muted disabled:opacity-50 whitespace-nowrap"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
          {syncing ? "Detecting…" : "Re-detect"}
        </button>
      </div>

      {/* Review queue — the uncertain candidates */}
      {candidates.length > 0 && (
        <Card className="border-amber-500/30 bg-amber-50/40 dark:bg-amber-950/10">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm flex items-center gap-2 text-amber-700 dark:text-amber-300">
              <Sparkles className="h-4 w-4" /> Needs review ({candidates.length})
            </CardTitle>
            <p className="text-xs text-muted-foreground">
              These look periodic but we&apos;re not sure. Confirm the ones that recur.
            </p>
          </CardHeader>
          <CardContent className="space-y-1">
            {candidates.map(s => (
              <div key={s.id} className="flex items-center justify-between gap-3 border-b last:border-0 py-2.5">
                <div className="min-w-0">
                  <div className="text-sm font-medium truncate flex items-center gap-1.5">
                    {s.merchant_label}
                    {s.suggested_category && (
                      <Badge cls="border-input text-muted-foreground">AI: {s.suggested_category}</Badge>
                    )}
                  </div>
                  <SeriesMeta s={s} />
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className="text-sm font-semibold text-destructive tabular-nums">
                    {formatINR(parseFloat(s.typical_amount))}
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      onClick={() => verdict(s.id, "confirmed")}
                      disabled={busyId === s.id}
                      title="Yes, recurring"
                      className="flex items-center gap-1 text-xs px-2 py-1 rounded bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 disabled:opacity-40 dark:bg-emerald-950/40 dark:text-emerald-300"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Yes
                    </button>
                    <button
                      onClick={() => verdict(s.id, "rejected")}
                      disabled={busyId === s.id}
                      title="Not recurring"
                      className="flex items-center gap-1 text-xs px-2 py-1 rounded bg-muted text-muted-foreground border border-input hover:bg-accent disabled:opacity-40"
                    >
                      <XCircle className="h-3.5 w-3.5" /> No
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {/* Tracked recurring */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm">Tracked recurring ({active.length})</CardTitle>
        </CardHeader>
        <CardContent>
          {active.length === 0 ? (
            <p className="text-sm text-muted-foreground py-6 text-center">
              Nothing tracked yet. Hit <strong>Re-detect</strong> to scan your transactions.
            </p>
          ) : (
            active.map(s => (
              <div key={s.id} className="flex items-center justify-between gap-3 border-b last:border-0 py-2.5">
                <div className="min-w-0">
                  <div className="text-sm font-medium truncate flex items-center gap-1.5">
                    {s.merchant_label}
                    {s.status === "confirmed" && (
                      <Badge cls="border-emerald-200 text-emerald-700 dark:text-emerald-300">confirmed</Badge>
                    )}
                    {s.confidence === "high" && s.status !== "confirmed" && (
                      <Badge cls="border-input text-muted-foreground">auto</Badge>
                    )}
                  </div>
                  <SeriesMeta s={s} />
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className="text-sm font-semibold text-destructive tabular-nums">
                    {formatINR(parseFloat(s.typical_amount))}
                  </span>
                  <button
                    onClick={() => verdict(s.id, "dismissed")}
                    disabled={busyId === s.id}
                    title="Stop tracking"
                    className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground disabled:opacity-40"
                  >
                    <EyeOff className="h-3.5 w-3.5" /> Hide
                  </button>
                </div>
              </div>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}
