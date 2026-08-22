"use client";

import { useId, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function CategorySection({
  label, icon, count, defaultOpen = true, children,
}: {
  label: string;
  // Pre-rendered by the (server) caller, e.g. icon={<Zap className="..." />} —
  // a bare component reference (LucideIcon) can't cross the server→client
  // boundary (React Server Components only allow plain data/rendered
  // elements as props, not function/class references).
  icon: ReactNode;
  count: number;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const contentId = useId();

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm">
          <button
            type="button"
            aria-expanded={open}
            aria-controls={contentId}
            onClick={() => setOpen(o => !o)}
            className="flex w-full items-center justify-between gap-2 text-left"
          >
            <span className="flex items-center gap-2">
              {icon}
              {label}
              <span className="text-xs font-normal text-muted-foreground">({count})</span>
            </span>
            {open
              ? <ChevronDown className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              : <ChevronRight className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
          </button>
        </CardTitle>
      </CardHeader>
      {open && <CardContent id={contentId}>{children}</CardContent>}
    </Card>
  );
}
