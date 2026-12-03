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

interface MetalRates {
  gold_24k: number;
  gold_22k: number;
  gold_18k: number;
  silver_999: number | null;
}

export function GoldClient({
  initialHoldings,
  initialRates,
}: {
  initialHoldings: Holding[];
  initialRates: MetalRates | null;
}) {
  const router = useRouter();
  const fileRef = useRef<HTMLInputElement>(null);
  const [holdings, setHoldings] = useState(initialHoldings);
  const [rates, setRates] = useState<MetalRates | null>(initialRates);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [buyForId, setBuyForId] = useState<string | null>(null);
  const [buyGrams, setBuyGrams] = useState("");
  const [buyCost, setBuyCost] = useState("");

  const totalCurrent = holdings.reduce((s, h) => s + (h.current_balance ? parseFloat(h.current_balance) : 0), 0);
  const totalInvested = holdings.reduce((s, h) => {
    const m = h.metadata as Record<string, unknown>;
    return s + Number(m?.invested_value ?? 0);
  }, 0);
  const totalPnl = totalCurrent - totalInvested;
  const totalPnlPct = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0;

  async function refreshHolding(id: string) {
    setBusy(id); setErr(null); setMsg(null);
    try {
      const updated = await api.holdings.autoValuation(id);
      setHoldings(hs => hs.map(h => (h.id === id ? updated : h)));
      const r = await api.holdings.metalsRates().catch(() => null);
      if (r) setRates(r);
      setMsg("Updated to latest live rate.");
      router.refresh();
    } catch {
      setErr("Could not refresh metal rate.");
    } finally {
      setBusy(null);
    }
  }

  async function refreshAll() {
    setBusy("all"); setErr(null); setMsg(null);
    try {
      const updatedList = await Promise.all(
        holdings.map(h =>
          (h.metadata as Record<string, unknown>)?.quantity_grams
            ? api.holdings.autoValuation(h.id).catch(() => h)
            : Promise.resolve(h)
        )
      );
      setHoldings(updatedList);
      const r = await api.holdings.metalsRates().catch(() => null);
      if (r) setRates(r);
      setMsg("All holdings priced at latest rates.");
      router.refresh();
    } finally {
      setBusy(null);
    }
  }

  async function uploadInvoice(file: File) {
    setBusy("upload"); setErr(null); setMsg(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/api/v1/holdings/gold/upload-invoice", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      if (data.status === "duplicate") {
        setMsg(`Invoice ${data.invoice_no} already imported.`);
      } else {
        setMsg(`Imported ${data.grams}g ${data.metal} (${formatINR(data.invested)}) from invoice ${data.invoice_no}.`);
      }
      const list = await api.holdings.list();
      setHoldings(list.filter(h => h.holding_type === "gold"));
      router.refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to parse invoice PDF.");
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function submitPurchase(id: string) {
    const g = parseFloat(buyGrams);
    const c = parseFloat(buyCost);
    if (!g || g <= 0 || isNaN(c) || c < 0) return;
    setBusy(`buy-${id}`); setErr(null); setMsg(null);
    try {
      const updated = await api.holdings.goldAddPurchase(id, { grams: g, total_cost_inr: c });
      setHoldings(hs => hs.map(h => (h.id === id ? updated : h)));
      setBuyForId(null); setBuyGrams(""); setBuyCost("");
      setMsg(`Added ${g}g purchase.`);
      router.refresh();
    } catch {
      setErr("Failed to record purchase.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* Live metal rates bar */}
      {rates && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-muted/30 px-4 py-2.5 text-xs">
          <span className="font-medium text-muted-foreground uppercase tracking-wide">Live India Rates / g:</span>
          <span>24K Gold <strong>{formatINR(rates.gold_24k)}</strong></span>
          <span>22K <strong>{formatINR(rates.gold_22k)}</strong></span>
          <span>18K <strong>{formatINR(rates.gold_18k)}</strong></span>
          {rates.silver_999 !== null && (
            <span>999 Silver <strong>{formatINR(rates.silver_999)}</strong></span>
          )}
        </div>
      )}

      {/* Summary cards */}
      {holdings.length > 0 && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <Card>
            <CardHeader className="pb-1"><CardTitle className="text-xs text-muted-foreground">Invested</CardTitle></CardHeader>
            <CardContent><p className="text-xl font-bold tabular-nums">{totalInvested > 0 ? formatINR(totalInvested) : "—"}</p></CardContent>
          </Card>
          <Card>
            <CardHeader className="pb-1"><CardTitle className="text-xs text-muted-foreground">Current Value</CardTitle></CardHeader>
            <CardContent><p className="text-xl font-bold tabular-nums">{formatINR(totalCurrent)}</p></CardContent>
          </Card>
          <Card className="col-span-2 sm:col-span-1">
            <CardHeader className="pb-1"><CardTitle className="text-xs text-muted-foreground">Total P&amp;L</CardTitle></CardHeader>
            <CardContent>
              {totalInvested > 0 ? (
                <p className={`text-xl font-bold tabular-nums ${totalPnl >= 0 ? "text-green-600" : "text-destructive"}`}>
                  {totalPnl >= 0 ? "+" : "−"}{formatINR(Math.abs(totalPnl))} ({totalPnl >= 0 ? "+" : ""}{totalPnlPct.toFixed(1)}%)
                </p>
              ) : (
                <p className="text-sm text-muted-foreground">Add invested amount to track P&amp;L</p>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Actions */}
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={fileRef}
          type="file"
          accept=".pdf"
          className="hidden"
          onChange={e => { const f = e.target.files?.[0]; if (f) uploadInvoice(f); }}
        />
        <Button size="sm" variant="outline" onClick={() => fileRef.current?.click()} disabled={busy !== null}>
          <Upload className="h-4 w-4 mr-1.5" />
          {busy === "upload" ? "Parsing invoice…" : "Upload Paytm / MMTC-PAMP Invoice"}
        </Button>
        {holdings.length > 0 && (
          <Button size="sm" variant="outline" onClick={refreshAll} disabled={busy !== null}>
            <RefreshCw className={`h-4 w-4 mr-1.5 ${busy === "all" ? "animate-spin" : ""}`} />
            Refresh Live Rates
          </Button>
        )}
        <AddHoldingDialog
          lockedType="gold"
          title="Add Gold / Silver"
          trigger={<Button size="sm"><Plus className="h-4 w-4 mr-1" />Add Gold / Silver</Button>}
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
          <p className="font-medium text-foreground">How to track Gold &amp; Silver</p>
          <ul className="list-disc list-inside space-y-0.5">
            <li><strong>Gmail Auto-Sync:</strong> Connect Google in Connections — Paytm / MMTC-PAMP tax invoice PDFs emailed to you are parsed automatically.</li>
            <li><strong>Upload Invoice PDF:</strong> Upload any MMTC-PAMP / Paytm Gold or Silver PDF invoice above (deduplicated by invoice number).</li>
            <li><strong>Manual / Physical / SGB:</strong> Add grams + invested ₹ manually, and use <strong>+ Add purchase</strong> for new buys. Live rates update daily.</li>
          </ul>
        </CardContent>
      </Card>

      {/* Holdings list */}
      {holdings.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No Gold or Silver holdings yet. Upload a Paytm / MMTC-PAMP invoice PDF or click &quot;Add Gold / Silver&quot;.
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {holdings.map(h => {
            const m = h.metadata as Record<string, unknown>;
            const metal = String(m?.metal ?? "gold").toUpperCase();
            const grams = Number(m?.quantity_grams ?? 0);
            const invested = Number(m?.invested_value ?? 0);
            const avgPx = Number(m?.average_price ?? 0);
            const unitPx = Number(m?.unit_price ?? 0);
            const current = h.current_balance ? parseFloat(h.current_balance) : null;
            const pnl = current !== null && invested > 0 ? current - invested : null;
            const pnlPct = pnl !== null && invested > 0 ? (pnl / invested) * 100 : null;
            const platform = m?.platform as string | undefined;
            const purity = m?.purity as string | undefined;
            const form = m?.form as string | undefined;

            return (
              <Card key={h.id}>
                <CardHeader className="pb-2">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <CardTitle className="text-base flex items-center gap-2">
                        {h.nickname}
                        <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-muted text-muted-foreground">{metal}</span>
                      </CardTitle>
                      <p className="text-xs text-muted-foreground">
                        {[platform, purity, form].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                    <div className="flex items-center gap-0.5">
                      <EditHoldingDialog holding={h} alwaysVisible />
                      <DeleteHoldingButton holding={h} alwaysVisible />
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-2.5">
                  <div className="flex items-baseline justify-between">
                    <div>
                      <p className="text-xl font-bold tabular-nums">{current !== null ? formatINR(current) : "—"}</p>
                      {h.balance_as_of && <p className="text-[11px] text-muted-foreground">as of {formatDate(h.balance_as_of)}</p>}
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
                    <span>Quantity: <strong className="text-foreground">{grams} g</strong></span>
                    <span>Invested: <strong className="text-foreground">{invested > 0 ? formatINR(invested) : "—"}</strong></span>
                    <span>Avg buy: <strong className="text-foreground">{avgPx > 0 ? `${formatINR(avgPx)}/g` : "—"}</strong></span>
                    <span>Live rate: <strong className="text-foreground">{unitPx > 0 ? `${formatINR(unitPx)}/g` : "—"}</strong></span>
                  </div>

                  <div className="flex flex-wrap gap-2 pt-1">
                    {grams > 0 && (
                      <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => refreshHolding(h.id)} disabled={busy !== null}>
                        <RefreshCw className={`h-3 w-3 mr-1 ${busy === h.id ? "animate-spin" : ""}`} />
                        Refresh rate
                      </Button>
                    )}
                    <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setBuyForId(buyForId === h.id ? null : h.id)}>
                      + Add purchase
                    </Button>
                  </div>

                  {buyForId === h.id && (
                    <div className="border rounded-md p-2.5 space-y-2 bg-muted/30">
                      <div className="grid grid-cols-2 gap-2">
                        <Input
                          type="number" min={0} step="0.0001" placeholder="Grams (e.g. 0.5)"
                          value={buyGrams} onChange={e => setBuyGrams(e.target.value)}
                          className="h-8 text-xs"
                        />
                        <Input
                          type="number" min={0} step="0.01" placeholder="Total paid (₹)"
                          value={buyCost} onChange={e => setBuyCost(e.target.value)}
                          className="h-8 text-xs"
                        />
                      </div>
                      <div className="flex gap-2">
                        <Button size="sm" className="h-7 text-xs" onClick={() => submitPurchase(h.id)} disabled={busy !== null}>
                          Save purchase
                        </Button>
                        <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setBuyForId(null)}>
                          Cancel
                        </Button>
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
