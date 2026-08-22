"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { Search, X } from "lucide-react";

interface Props {
  defaultValue?: string;
  base: Record<string, string | undefined>;
}

function buildHref(base: Record<string, string | undefined>, search: string) {
  const merged = { ...base, search: search || undefined, page: "1" };
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(merged)) {
    if (v && v !== "all") q.set(k, v);
  }
  const qs = q.toString();
  return `/transactions${qs ? `?${qs}` : ""}`;
}

export function SearchBar({ defaultValue, base }: Props) {
  const router = useRouter();
  const [value, setValue] = useState(defaultValue ?? "");
  const [isPending, startTransition] = useTransition();

  function submit(v: string) {
    startTransition(() => {
      router.push(buildHref(base, v));
    });
  }

  return (
    <div className="relative">
      <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground pointer-events-none" />
      <input
        type="text"
        value={value}
        onChange={e => setValue(e.target.value)}
        onKeyDown={e => {
          if (e.key === "Enter") submit(value);
          if (e.key === "Escape") { setValue(""); submit(""); }
        }}
        placeholder="Search descriptions… (Enter to apply)"
        className="w-full h-10 rounded-md border border-input bg-background pl-9 pr-9 text-sm focus:outline-none focus:ring-2 focus:ring-ring placeholder:text-muted-foreground"
      />
      {value && (
        <button
          onClick={() => { setValue(""); submit(""); }}
          className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      )}
      {isPending && (
        <div className="absolute right-3 top-1/2 -translate-y-1/2 h-4 w-4 rounded-full border-2 border-primary border-t-transparent animate-spin" />
      )}
    </div>
  );
}
