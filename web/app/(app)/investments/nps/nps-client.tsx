"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { RefreshCw, Upload, Plus, CheckCircle2, XCircle } from "lucide-react";
import { api, type Holding } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatINR, formatDate } from "@/lib/utils";
import { AddHoldingDialog } from "@/components/holdings/add-holding-dialog";
import { EditHoldingDialog } from "@/components/holdings/edit-holding-dialog";
import { DeleteHoldingButton } from "@/components/holdings/delete-holding-button";

const ASSET_CLASS_LABEL: Record<string, string> = {
  E: "Equity (E)",
  C: "Corporate Bonds (C)",
  G: "Govt Securities (G)",
  A: "Alternative (A)",
};

export function NpsClient({ initialHoldings }: { initialHoldings: Holding[] }) {
  const router = useRouter();
  const fileRef = useRef<HTMLInputElement>(null);
  const [holdings, setHoldings] = useState(initialHoldings);
  const [pdfPassword, setPdfPassword] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const totalCurrent = holdings.reduce((s, h) => s + (h.current_balance ? parseFloat(h.current_balance) : 0), 0);
  const totalInvested = holdings.reduce((s, h) => {
    const m = h.metadata as Record<string, unknown>;
    return s + Number(m?.invested_value ?? 0);
  }, 0);
  const totalPnl = totalCurrent - totalInvested;
  const totalPnlPct = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0;

  // Asset class allocation across E/C/G/A
  const byAssetClass: Record<string, number> = {};
  for (const h of holdings) {
    const m = h.metadata as Record<string, unknown>;
    const ac = String(m?.asset_class ?? "").toUpperCase();
    const val = h.current_balance ? parseFloat(h.current_balance) : 0;
    if (ac && val > 0) byAssetClass[ac] = (byAssetClass[ac] ?? 0) + val;
  }

  async function refreshAllNavs() {
    setBusy("refresh"); setErr(null); setMsg(null);
    try {
      const res = await api.holdings.npsRefreshAll();
      const list = await api.holdings.list();
      setHoldings(list.filter(h => h.holding_type === "nps"));
      setMsg(`Refreshed live NAVs from npsnav.in for ${res.updated} scheme(s).`);
      router.refresh();
    } catch {
      setErr("Could not refresh NPS NAVs from npsnav.in.");
    } finally {
      setBusy(null);
    }
  }

  async function uploadStatement(file: File) {
    setBusy("upload"); setErr(null); setMsg(null);
    try {
      const form = new FormData();
      form.append("file", file);
      if (pdfPassword.trim()) form.append("password", pdfPassword.trim());
      const res = await fetch("/api/v1/holdings/nps/upload", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      setMsg(
        `Synced ${data.schemes_count} scheme(s) for PRAN ••••${data.pran_last4} (${data.tier}) as of ${data.as_of}.`
      );
      setPdfPassword("");
      const list = await api.holdings.list();
      setHoldings(list.filter(h => h.holding_type === "nps"));
      router.refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to parse NPS statement PDF.");
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  return (
    <div className="space-y-6">
      {holdings.length > 0 && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <Card>
            <CardHeader className="pb-1"><CardTitle className="text-xs text-muted-foreground">Total Contribution</CardTitle></CardHeader>
            <CardContent><p className="text-xl font-bold tabular-nums">{totalInvested > 0 ? formatINR(totalInvested) : "—"}</p></CardContent>
          </Card>
          <Card>
            <CardHeader className="pb-1"><CardTitle className="text-xs text-muted-foreground">Current Corpus</CardTitle></CardHeader>
            <CardContent><p className="text-xl font-bold tabular-nums">{formatINR(totalCurrent)}</p></CardContent>
          </Card>
          <Card className="col-span-2 sm:col-span-1">
            <CardHeader className="pb-1"><CardTitle className="text-xs text-muted-foreground">Notional Gain / P&amp;L</CardTitle></CardHeader>
            <CardContent>
              {totalInvested > 0 ? (
                <p className={`text-xl font-bold tabular-nums ${totalPnl >= 0 ? "text-green-600" : "text-destructive"}`}>
                  {totalPnl >= 0 ? "+" : "−"}{formatINR(Math.abs(totalPnl))} ({totalPnl >= 0 ? "+" : ""}{totalPnlPct.toFixed(1)}%)
                </p>
              ) : (
                <p className="text-sm text-muted-foreground">Upload statement or set invested amount</p>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {totalCurrent > 0 && Object.keys(byAssetClass).length > 0 && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Asset Allocation</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-4 text-xs">
            {Object.entries(byAssetClass).map(([ac, val]) => (
              <div key={ac}>
                <span className="text-muted-foreground">{ASSET_CLASS_LABEL[ac] ?? ac}: </span>
                <strong className="tabular-nums">{((val / totalCurrent) * 100).toFixed(1)}%</strong>
                <span className="text-muted-foreground ml-1">({formatINR(val)})</span>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {/* Actions */}
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={fileRef}
          type="file"
          accept=".pdf"
          className="hidden"
          onChange={e => { const f = e.target.files?.[0]; if (f) uploadStatement(f); }}
        />
        <Input
          type="password"
          placeholder="PDF password (if encrypted)"
          value={pdfPassword}
          onChange={e => setPdfPassword(e.target.value)}
          className="w-48 h-8 text-xs"
        />
        <Button size="sm" variant="outline" onClick={() => fileRef.current?.click()} disabled={busy !== null}>
          <Upload className="h-4 w-4 mr-1.5" />
          {busy === "upload" ? "Parsing PDF…" : "Upload Protean Statement PDF"}
        </Button>
        {holdings.length > 0 && (
          <Button size="sm" variant="outline" onClick={refreshAllNavs} disabled={busy !== null}>
            <RefreshCw className={`h-4 w-4 mr-1.5 ${busy === "refresh" ? "animate-spin" : ""}`} />
            {busy === "refresh" ? "Refreshing…" : "Refresh Live NAVs"}
          </Button>
        )}
        <AddHoldingDialog
          lockedType="nps"
          title="Add NPS Scheme"
          trigger={<Button size="sm"><Plus className="h-4 w-4 mr-1" />Add NPS Scheme</Button>}
        />
      </div>

      {err && (
        <div className="flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <XCircle className="h-4 w-4 shrink-0" /> {err}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-md border border-green-500/30 bg-green-50/70 dark:bg-green-950/30 px-3 py-2 text-xs text-green-700 dark:text-green-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {msg}
        </div>
      )}

      <Card className="bg-muted/20">
        <CardContent className="py-3 text-xs text-muted-foreground space-y-1">
          <p className="font-medium text-foreground">How to track NPS</p>
          <ul className="list-disc list-inside space-y-0.5">
            <li><strong>Protean (NSDL CRA) PDF:</strong> Connect Gmail for automatic sync of emailed statements, or upload your PDF above (enter PDF password if encrypted, or save DOB in Settings).</li>
            <li><strong>Manual Scheme Setup:</strong> Click <strong>Add NPS Scheme</strong> and enter any <span className="font-mono">npsnav.in</span> scheme code (e.g. <span className="font-mono">SM008018</span>) + units + invested ₹. NAVs refresh daily at 22:00 IST.</li>
          </ul>
        </CardContent>
      </Card>

      {holdings.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No NPS holdings yet. Upload your Protean (NSDL CRA) statement PDF or add a scheme code (e.g. SM008018).
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {holdings.map(h => {
            const m = h.metadata as Record<string, unknown>;
            const code = m?.scheme_code as string | undefined;
            const tier = (m?.tier as string | undefined) ?? "Tier I";
            const units = Number(m?.units ?? m?.quantity ?? 0);
            const nav = Number(m?.unit_price ?? 0);
            const invested = Number(m?.invested_value ?? 0);
            const current = h.current_balance ? parseFloat(h.current_balance) : null;
            const pnl = current !== null && invested > 0 ? current - invested : null;
            const pnlPct = pnl !== null && invested > 0 ? (pnl / invested) * 100 : null;
            const returns = m?.returns as Record<string, string> | undefined;

            return (
              <Card key={h.id}>
                <CardHeader className="pb-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <CardTitle className="text-sm font-semibold leading-snug">{h.nickname}</CardTitle>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        {[code, tier, h.institution].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                    <div className="flex items-center gap-0.5 shrink-0">
                      <EditHoldingDialog holding={h} alwaysVisible />
                      <DeleteHoldingButton holding={h} alwaysVisible />
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-2">
                  <div className="flex items-baseline justify-between">
                    <div>
                      <p className="text-xl font-bold tabular-nums">{current !== null ? formatINR(current) : "—"}</p>
                      {h.balance_as_of && <p className="text-[11px] text-muted-foreground">NAV as of {formatDate(h.balance_as_of)}</p>}
                    </div>
                    {pnl !== null && pnlPct !== null && (
                      <div className="text-right">
                        <p className={`text-sm font-semibold tabular-nums ${pnl >= 0 ? "text-green-600" : "text-destructive"}`}>
                          {pnl >= 0 ? "+" : "−"}{formatINR(Math.abs(pnl))}
                        </p>
                        <p className={`text-xs ${pnl >= 0 ? "text-green-600" : "text-destructive"}`}>
                          {pnl >= 0 ? "+" : ""}{pnlPct.toFixed(2)}%
                        </p>
                      </div>
                    )}
                  </div>
                  <div className="text-xs text-muted-foreground grid grid-cols-2 gap-1 pt-1 border-t">
                    <span>Units: <strong className="text-foreground">{units > 0 ? units.toFixed(4) : "—"}</strong></span>
                    <span>NAV: <strong className="text-foreground">{nav > 0 ? `₹${nav.toFixed(4)}` : "—"}</strong></span>
                    <span>Invested: <strong className="text-foreground">{invested > 0 ? formatINR(invested) : "—"}</strong></span>
                    {returns?.["1Y"] && (
                      <span>1Y Return: <strong className="text-foreground">{returns["1Y"]}</strong></span>
                    )}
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
