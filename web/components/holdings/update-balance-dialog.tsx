"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Wallet, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { api, type Holding } from "@/lib/api";

export function UpdateBalanceDialog({ holding, alwaysVisible }: { holding: Holding; alwaysVisible?: boolean }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const meta = holding.metadata as Record<string, unknown>;
  const fdPrincipal = holding.holding_type === "fd" ? (meta?.principal_amount as number | undefined) : undefined;
  const [value, setValue] = useState(holding.current_balance ?? (fdPrincipal ? String(fdPrincipal) : ""));
  const [asOfDate, setAsOfDate] = useState(new Date().toISOString().slice(0, 10));
  const [loading, setLoading] = useState(false);
  const [autoLoading, setAutoLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canAutoPrice = holding.holding_type === "gold" && !!(holding.metadata as Record<string, unknown>)?.quantity_grams;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await api.holdings.addValuation(holding.id, { value: parseFloat(value), as_of_date: asOfDate });
      setOpen(false);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update balance");
    } finally {
      setLoading(false);
    }
  }

  async function handleAutoPrice() {
    setError(null);
    setAutoLoading(true);
    try {
      await api.holdings.autoValuation(holding.id);
      setOpen(false);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't fetch today's gold price");
    } finally {
      setAutoLoading(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="icon" variant="ghost" className={`h-7 w-7 ${alwaysVisible ? "" : "opacity-0 group-hover:opacity-100"}`}>
          <Wallet className="h-3.5 w-3.5" />
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-sm">
        <DialogHeader><DialogTitle>Update Balance — {holding.nickname}</DialogTitle></DialogHeader>

        {canAutoPrice && (
          <div className="pb-2">
            <Button
              type="button" variant="secondary" className="w-full"
              disabled={autoLoading}
              onClick={handleAutoPrice}
            >
              <Sparkles className="h-3.5 w-3.5" />
              {autoLoading ? "Fetching today's price..." : "Use today's gold price"}
            </Button>
            <p className="text-xs text-muted-foreground mt-1.5">
              Computed from live spot gold + USD/INR rate, purity-adjusted — an
              estimate, not a jeweller&apos;s buy-back quote. Or enter a value manually below.
            </p>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4 mt-2">
          <div className="space-y-1.5">
            <Label>Current value (₹)</Label>
            <Input
              type="number" min={0} step="0.01" required autoFocus
              value={value}
              onChange={e => setValue(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label>As of date</Label>
            <Input
              type="date" required
              value={asOfDate}
              onChange={e => setAsOfDate(e.target.value)}
            />
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={loading}>{loading ? "Saving..." : "Save"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
