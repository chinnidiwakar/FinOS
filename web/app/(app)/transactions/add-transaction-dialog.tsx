"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, type Holding } from "@/lib/api";

type Mode = "expense" | "income" | "transfer";

const COMMON_CATEGORIES = [
  "Food & Dining",
  "Groceries",
  "Transport",
  "Shopping",
  "Utilities",
  "Entertainment",
  "Health",
  "Other",
];

export function AddTransactionDialog({
  holdings,
  defaultAccountId,
}: {
  holdings: Holding[];
  defaultAccountId?: string;
}) {
  const router = useRouter();
  const activeAccounts = holdings.filter(h =>
    h.is_active && ["savings_account", "current_account", "credit_card", "wallet"].includes(h.holding_type),
  );
  const defaultWallet = activeAccounts.find(h => h.holding_type === "wallet");

  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Mode>("expense");
  const [accountId, setAccountId] = useState<string>(defaultAccountId ?? defaultWallet?.id ?? activeAccounts[0]?.id ?? "");
  const [counterAccountId, setCounterAccountId] = useState<string>(defaultWallet?.id ?? "");
  const [amount, setAmount] = useState("");
  const [txnDate, setTxnDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("Food & Dining");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const num = Number(amount);
    if (!accountId || !Number.isFinite(num) || num <= 0) {
      setError("Enter a valid account and positive amount.");
      return;
    }
    if (mode === "transfer" && (!counterAccountId || counterAccountId === accountId)) {
      setError("Pick two different accounts for a transfer.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.transactions.create({
        account_id: accountId,
        txn_date: txnDate,
        amount: num,
        direction: mode === "income" ? "credit" : "debit",
        description: description.trim() || (mode === "transfer" ? "Wallet / Cash Top-up" : "Manual transaction"),
        merchant: description.trim() || null,
        category: mode === "transfer" ? "Transfer" : category,
        txn_type: mode === "transfer" ? "transfer" : "standard",
        notes: notes.trim() || null,
        counter_account_id: mode === "transfer" ? counterAccountId : null,
      });
      setOpen(false);
      setAmount("");
      setDescription("");
      setNotes("");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save transaction");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="default" className="shrink-0 gap-1.5 text-xs">
          <Plus className="h-3.5 w-3.5" /> Add transaction
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add manual transaction</DialogTitle>
        </DialogHeader>
        <div className="grid grid-cols-3 gap-1 rounded-md bg-muted p-1 text-xs">
          {(["expense", "income", "transfer"] as Mode[]).map(m => (
            <button
              key={m}
              type="button"
              onClick={() => setMode(m)}
              className={`rounded py-1.5 font-medium capitalize transition-colors ${
                mode === m ? "bg-background shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {m === "transfer" ? "Top-up / Transfer" : m}
            </button>
          ))}
        </div>
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="space-y-1">
            <Label className="text-xs">{mode === "transfer" ? "From account" : "Account / Wallet"}</Label>
            <Select value={accountId} onValueChange={setAccountId}>
              <SelectTrigger><SelectValue placeholder="Select account" /></SelectTrigger>
              <SelectContent>
                {activeAccounts.map(h => (
                  <SelectItem key={h.id} value={h.id}>{h.nickname}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {mode === "transfer" && (
            <div className="space-y-1">
              <Label className="text-xs">To account / Wallet</Label>
              <Select value={counterAccountId} onValueChange={setCounterAccountId}>
                <SelectTrigger><SelectValue placeholder="Select destination" /></SelectTrigger>
                <SelectContent>
                  {activeAccounts.filter(h => h.id !== accountId).map(h => (
                    <SelectItem key={h.id} value={h.id}>{h.nickname}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <Label className="text-xs">Amount (INR)</Label>
              <Input type="number" step="0.01" min="0.01" required value={amount} onChange={e => setAmount(e.target.value)} placeholder="120.00" />
            </div>
            <div className="space-y-1">
              <Label className="text-xs">Date</Label>
              <Input type="date" required value={txnDate} onChange={e => setTxnDate(e.target.value)} />
            </div>
          </div>
          <div className="space-y-1">
            <Label className="text-xs">Description / Merchant</Label>
            <Input value={description} onChange={e => setDescription(e.target.value)} placeholder={mode === "transfer" ? "UPI Lite load / ATM cash" : "Chai, Auto, Groceries…"} />
          </div>
          {mode !== "transfer" && (
            <div className="space-y-1">
              <Label className="text-xs">Category</Label>
              <Select value={category} onValueChange={setCategory}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  {COMMON_CATEGORIES.map(c => (
                    <SelectItem key={c} value={c}>{c}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          <div className="space-y-1">
            <Label className="text-xs">Notes (optional)</Label>
            <Input value={notes} onChange={e => setNotes(e.target.value)} placeholder="Optional note" />
          </div>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="outline" size="sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" size="sm" disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
