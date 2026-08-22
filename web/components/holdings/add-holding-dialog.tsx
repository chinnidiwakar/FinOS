"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { HoldingForm, type HoldingFormData } from "./holding-form";
import { api } from "@/lib/api";

interface Props {
  prefill?: Partial<HoldingFormData>;
  trigger?: React.ReactNode;
  /** Force a single holding_type and hide the Type selector — used by the
   *  dedicated /investments/{ppf,nps,gold} pages so Add always creates that type. */
  lockedType?: string;
  title?: string;
}

export function AddHoldingDialog({ prefill, trigger, lockedType, title = "Add Account" }: Props = {}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [recovered, setRecovered] = useState<number | null>(null);

  async function handleSave(data: Parameters<typeof api.holdings.create>[0]) {
    const created = await api.holdings.create(data);
    router.refresh();
    if (created.reconciled) {
      // Matched a backlog of previously-unresolved transactions — show the
      // result instead of closing immediately, so it doesn't go unnoticed.
      setRecovered(created.reconciled);
      return;
    }
    setOpen(false);
  }

  function reset(next: boolean) {
    setOpen(next);
    if (!next) setRecovered(null);
  }

  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogTrigger asChild>
        {trigger ?? <Button size="sm"><Plus className="h-4 w-4" />Add Account</Button>}
      </DialogTrigger>
      <DialogContent className="max-w-lg">
        <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
        {recovered !== null ? (
          <div className="space-y-4">
            <p className="text-sm text-green-600">
              Recovered {recovered} transaction{recovered === 1 ? "" : "s"} that were waiting on this account.
            </p>
            <Button onClick={() => reset(false)}>Done</Button>
          </div>
        ) : (
          <HoldingForm prefill={prefill} lockedType={lockedType} onSave={handleSave} onCancel={() => setOpen(false)} />
        )}
      </DialogContent>
    </Dialog>
  );
}
