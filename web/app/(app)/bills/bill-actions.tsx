"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Check, X, Plus, RotateCcw } from "lucide-react";
import { api, type Bill, type BillCategory } from "@/lib/api";
import { BILL_CATEGORIES } from "@/lib/bill-categories";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export function BillRowActions({ bill }: { bill: Bill }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function act(status: "paid" | "dismissed" | "open") {
    setBusy(true);
    try {
      await api.bills.patch(bill.id, status);
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  if (bill.status !== "open") {
    return (
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        onClick={() => act("open")}
        className="text-muted-foreground"
        title="Reopen bill"
      >
        <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" /> Undo
      </Button>
    );
  }

  return (
    <div className="flex items-center gap-1.5">
      <Button size="sm" variant="outline" disabled={busy} onClick={() => act("paid")}>
        <Check className="h-3.5 w-3.5" aria-hidden="true" /> Paid
      </Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => act("dismissed")}
        className="text-muted-foreground">
        <X className="h-3.5 w-3.5" aria-hidden="true" /> Dismiss
      </Button>
    </div>
  );
}

export function AddBillForm() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [biller, setBiller] = useState("");
  const [amount, setAmount] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [category, setCategory] = useState<BillCategory>("other");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!biller || !amount || !dueDate) return;
    setBusy(true);
    try {
      await api.bills.create({ kind: "utility", category, biller, amount_due: amount, due_date: dueDate });
      setBiller(""); setAmount(""); setDueDate(""); setCategory("other"); setOpen(false);
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        <Plus className="h-3.5 w-3.5" aria-hidden="true" /> Add bill
      </Button>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
      <div className="flex flex-col gap-1">
        <label htmlFor="bill-category" className="text-[10px] uppercase text-muted-foreground">Category</label>
        <Select value={category} onValueChange={(v) => setCategory(v as BillCategory)}>
          <SelectTrigger id="bill-category" className="h-9 w-36"><SelectValue /></SelectTrigger>
          <SelectContent>
            {BILL_CATEGORIES.map(c => <SelectItem key={c.value} value={c.value}>{c.label}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="bill-biller" className="text-[10px] uppercase text-muted-foreground">Biller</label>
        <Input id="bill-biller" value={biller} onChange={(e) => setBiller(e.target.value)} placeholder="BESCOM" className="h-9 w-40" />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="bill-amount" className="text-[10px] uppercase text-muted-foreground">Amount</label>
        <Input id="bill-amount" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="1200" inputMode="decimal" className="h-9 w-28" />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="bill-due-date" className="text-[10px] uppercase text-muted-foreground">Due date</label>
        <Input id="bill-due-date" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="h-9 w-40" />
      </div>
      <Button size="sm" type="submit" disabled={busy}>Save</Button>
      <Button size="sm" type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
    </form>
  );
}
