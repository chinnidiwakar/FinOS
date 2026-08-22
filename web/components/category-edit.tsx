"use client";

import { useState, useRef } from "react";
import { Check, ChevronDown } from "lucide-react";
import { api } from "@/lib/api";
import { FloatingPanel } from "@/components/floating-panel";

export const CATEGORIES = [
  "Food & Dining", "Groceries", "Transport", "Fuel", "Shopping",
  "Entertainment", "Health", "Utilities", "Rent", "Salary",
  "Dividend Income", "Investments", "Transfer", "EMI", "Insurance",
  "Education", "Travel", "Banking Fees", "Credit Card Payment",
  "Subscription", "Lending", "Other",
];

export const CAT_COLORS: Record<string, string> = {
  "Food & Dining":       "bg-orange-100 text-orange-700 border-orange-200 dark:bg-orange-900/40 dark:text-orange-300 dark:border-orange-700",
  "Groceries":           "bg-lime-100 text-lime-700 border-lime-200 dark:bg-lime-900/40 dark:text-lime-300 dark:border-lime-700",
  "Transport":           "bg-sky-100 text-sky-700 border-sky-200 dark:bg-sky-900/40 dark:text-sky-300 dark:border-sky-700",
  "Fuel":                "bg-yellow-100 text-yellow-700 border-yellow-200 dark:bg-yellow-900/40 dark:text-yellow-300 dark:border-yellow-700",
  "Shopping":            "bg-violet-100 text-violet-700 border-violet-200 dark:bg-violet-900/40 dark:text-violet-300 dark:border-violet-700",
  "Entertainment":       "bg-pink-100 text-pink-700 border-pink-200 dark:bg-pink-900/40 dark:text-pink-300 dark:border-pink-700",
  "Health":              "bg-red-100 text-red-700 border-red-200 dark:bg-red-900/40 dark:text-red-300 dark:border-red-700",
  "Utilities":           "bg-cyan-100 text-cyan-700 border-cyan-200 dark:bg-cyan-900/40 dark:text-cyan-300 dark:border-cyan-700",
  "Investments":         "bg-indigo-100 text-indigo-700 border-indigo-200 dark:bg-indigo-900/40 dark:text-indigo-300 dark:border-indigo-700",
  "Salary":              "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-900/40 dark:text-emerald-300 dark:border-emerald-700",
  "Dividend Income":     "bg-teal-100 text-teal-700 border-teal-200 dark:bg-teal-900/40 dark:text-teal-300 dark:border-teal-700",
  "Transfer":            "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800/60 dark:text-slate-400 dark:border-slate-600",
  "Credit Card Payment": "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800/60 dark:text-slate-400 dark:border-slate-600",
  "EMI":                 "bg-red-100 text-red-700 border-red-200 dark:bg-red-900/40 dark:text-red-300 dark:border-red-700",
  "Insurance":           "bg-blue-100 text-blue-700 border-blue-200 dark:bg-blue-900/40 dark:text-blue-300 dark:border-blue-700",
  "Education":           "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/40 dark:text-amber-300 dark:border-amber-700",
  "Rent":                "bg-orange-100 text-orange-700 border-orange-200 dark:bg-orange-900/40 dark:text-orange-300 dark:border-orange-700",
  "Banking Fees":        "bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800/60 dark:text-slate-400 dark:border-slate-600",
  "Lending":             "bg-purple-100 text-purple-700 border-purple-200 dark:bg-purple-900/40 dark:text-purple-300 dark:border-purple-700",
  "Travel":              "bg-sky-100 text-sky-700 border-sky-200 dark:bg-sky-900/40 dark:text-sky-300 dark:border-sky-700",
  "Subscription":        "bg-rose-100 text-rose-700 border-rose-200 dark:bg-rose-900/40 dark:text-rose-300 dark:border-rose-700",
  "Other":               "bg-gray-100 text-gray-600 border-gray-200 dark:bg-gray-800/60 dark:text-gray-400 dark:border-gray-600",
};

const DROPDOWN_HEIGHT = 290;

interface Props {
  txnId: string;
  category: string | null;
  userCategory: string | null;
  usedCategories?: string[];
  /** When true, renders an always-visible inline picker instead of a popover trigger. */
  inline?: boolean;
}

function CategoryPicker({
  committed,
  saving,
  usedCategories = [],
  onSave,
}: {
  committed: string | null;
  saving: boolean;
  usedCategories: string[];
  onSave: (value: string) => void;
}) {
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  // Merge used categories (not in standard list) at the top
  const extraUsed = usedCategories.filter(c => !CATEGORIES.includes(c));
  const allCategories = extraUsed.length > 0 ? [...extraUsed, ...CATEGORIES] : CATEGORIES;

  const filtered = query.trim()
    ? allCategories.filter(c => c.toLowerCase().includes(query.toLowerCase()))
    : allCategories;

  const showCustom = query.trim() && !allCategories.some(c => c.toLowerCase() === query.trim().toLowerCase());

  return (
    <>
      <div className="flex items-center border-b px-3">
        <input
          ref={inputRef}
          value={query}
          onChange={e => setQuery(e.target.value)}
          onKeyDown={e => {
            if (e.key === "Enter" && query.trim()) onSave(query);
          }}
          placeholder="Search or type custom…"
          className="flex-1 py-2.5 text-sm sm:text-xs outline-none bg-transparent placeholder:text-muted-foreground"
          disabled={saving}
        />
        {query.trim() && (
          <button onClick={() => onSave(query)} className="text-primary pl-1 shrink-0" disabled={saving}>
            <Check className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
      <div className="max-h-60 overflow-y-auto py-1">
        {showCustom && (
          <button onClick={() => onSave(query)} className="w-full px-3 py-1.5 text-left text-xs font-medium text-primary hover:bg-accent">
            Use &ldquo;{query.trim()}&rdquo;
          </button>
        )}
        {extraUsed.length > 0 && !query.trim() && (
          <p className="px-3 pt-1 pb-0.5 text-[10px] font-medium text-muted-foreground uppercase tracking-wide">Previously used</p>
        )}
        {filtered.map((cat, i) => {
          const isSelected = cat === committed;
          const isSeparator = extraUsed.length > 0 && !query.trim() && i === extraUsed.length;
          return (
            <div key={cat}>
              {isSeparator && (
                <p className="px-3 pt-2 pb-0.5 text-[10px] font-medium text-muted-foreground uppercase tracking-wide border-t mt-1">Standard</p>
              )}
              <button
                onClick={() => onSave(cat)}
                className={`w-full flex items-center gap-2 px-3 py-2 sm:py-1.5 text-left text-sm hover:bg-accent transition-colors ${isSelected ? "bg-accent/50" : ""}`}
              >
                <span className={`w-2 h-2 rounded-full shrink-0 ${(CAT_COLORS[cat] ?? "bg-gray-100").split(" ")[0].replace("100", "400") || "bg-gray-400"}`} />
                <span className={isSelected ? "font-semibold" : ""}>{cat}</span>
                {isSelected && <Check className="h-3 w-3 ml-auto text-primary shrink-0" />}
              </button>
            </div>
          );
        })}
      </div>
    </>
  );
}

export function CategoryEdit({ txnId, category, userCategory, usedCategories = [], inline = false }: Props) {
  const [committed, setCommitted] = useState<string | null>(userCategory ?? category);
  const [isUserSet, setIsUserSet]  = useState(!!userCategory);
  const [open, setOpen]            = useState(false);
  const [saving, setSaving]        = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);

  async function save(value: string) {
    const trimmed = value.trim();
    if (!trimmed) return;
    setSaving(true);
    setOpen(false);
    try {
      await api.transactions.updateCategory(txnId, trimmed);
      setCommitted(trimmed);
      setIsUserSet(true);
    } finally {
      setSaving(false);
    }
  }

  const colors = committed ? (CAT_COLORS[committed] ?? "bg-gray-100 text-gray-600 border-gray-200 dark:bg-gray-800/60 dark:text-gray-400 dark:border-gray-600") : null;

  // Inline mode: always-visible picker (used in the expanded detail panel)
  if (inline) {
    return (
      <div className="rounded-lg border bg-popover text-popover-foreground overflow-hidden">
        <CategoryPicker committed={committed} saving={saving} usedCategories={usedCategories} onSave={save} />
      </div>
    );
  }

  // Default mode: badge trigger + floating panel
  return (
    <>
      <button
        ref={triggerRef}
        onClick={() => { setOpen(true); }}
        disabled={saving}
        className="group flex items-center gap-0.5 max-w-full"
        title={committed ? `${committed} — click to change` : "Click to assign category"}
      >
        {committed ? (
          <span className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap cursor-pointer transition-opacity hover:opacity-80 ${colors} ${isUserSet ? "" : "border-dashed"}`}>
            {saving ? "…" : committed}
            <ChevronDown className="h-3 w-3 opacity-40" />
          </span>
        ) : (
          <span className="text-xs text-muted-foreground hover:text-foreground transition-colors cursor-pointer">
            {saving ? "…" : "+ add"}
          </span>
        )}
      </button>
      <FloatingPanel
        open={open}
        onOpenChange={(next) => { setOpen(next); }}
        anchorRef={triggerRef}
        panelId={`cat-panel-${txnId}`}
        title="Category"
        width={220}
        estimatedHeight={DROPDOWN_HEIGHT}
      >
        <CategoryPicker committed={committed} saving={saving} usedCategories={usedCategories} onSave={save} />
      </FloatingPanel>
    </>
  );
}
