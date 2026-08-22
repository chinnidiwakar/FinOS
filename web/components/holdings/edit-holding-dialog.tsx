"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { HoldingForm } from "./holding-form";
import { api, type Holding } from "@/lib/api";

export function EditHoldingDialog({ holding, alwaysVisible }: { holding: Holding; alwaysVisible?: boolean }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="icon" variant="ghost" className={`h-7 w-7 ${alwaysVisible ? "" : "opacity-0 group-hover:opacity-100"}`}>
          <Pencil className="h-3.5 w-3.5" />
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-lg">
        <DialogHeader><DialogTitle>Edit Account</DialogTitle></DialogHeader>
        <HoldingForm
          initial={holding}
          editMode
          onSave={async (data) => {
            await api.holdings.update(holding.id, {
              nickname:    data.nickname,
              institution: data.institution,
              metadata:    data.metadata,
            });
            setOpen(false);
            router.refresh();
          }}
          onCancel={() => setOpen(false)}
        />
      </DialogContent>
    </Dialog>
  );
}
