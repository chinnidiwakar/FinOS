"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, type Holding } from "@/lib/api";

export function DeleteHoldingButton({ holding, alwaysVisible }: { holding: Holding; alwaysVisible?: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function handleDelete() {
    if (!confirm(`Delete "${holding.nickname}"? This removes its balance history too.`)) return;
    setBusy(true);
    try {
      await api.holdings.delete(holding.id);
      router.refresh();
    } catch {
      alert("Couldn't delete — it may have linked transactions. Deactivate it instead via Edit.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Button
      size="icon" variant="ghost"
      className={`h-7 w-7 hover:text-destructive ${alwaysVisible ? "" : "opacity-0 group-hover:opacity-100"}`}
      disabled={busy}
      onClick={handleDelete}
    >
      <Trash2 className="h-3.5 w-3.5" />
    </Button>
  );
}
