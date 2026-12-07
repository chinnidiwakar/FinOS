"use client";

import { useState, useRef } from "react";
import { Check, ChevronDown } from "lucide-react";
import { api } from "@/lib/api";
import { FloatingPanel } from "@/components/floating-panel";

export const CATEGORIES = [
  "Food & Dining", "Groceries", "Transport", "Fuel", "Shopping",
  "Entertainment", "Health", "Utilities", "Rent", "Rent Received", "Salary",
  "Honorarium / Consulting", "Business / Side Income", "Interest Income",
  "Dividend Income", "Investments", "Transfer", "EMI", "Insurance",
  "Education", "Travel", "Banking Fees", "Credit Card Payment", "Refund",
  "Subscription", "Lending", "Other",
];

// "Not my money" money natures — see api/models/transactions.py::MoneyNature.
// Grouped by which way the balance moves so the picker reads naturally.
export const NATURE_OPTIONS: { value: string; label: string; hint: string }[] = [
  { value: "reimbursement", label: "They owe me (reimbursement)", hint: "I paid for them" },
  { value: "lending",       label: "They owe me (lent)",           hint: "I lent money" },
  { value: "custody",       label: "I hold for them",              hint: "Their money, kept safe" },
  { value: "borrowing",     label: "I borrowed",                   hint: "I owe them" },
  { value: "pass_through",  label: "Pass-through",                 hint: "In then out — nets zero" },
];

export const NATURE_LABELS: Record<string, string> = {
  lending: "Lent out",
  reimbursement: "Reimbursement",
  custody: "Held for Others",
  borrowing: "Borrowing",
  pass_through: "Pass-through",
};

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
  "Refund":              "bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-900/40 dark:text-emerald-300 dark:border-emerald-700",
  "EMI":                 "bg-red-100 text-red-700 border-red-200 dark:bg-red-900/40 dark:text-red-300 dark:border-red-700",
  "Insurance":           "bg-blue-100 text-blue-700 border-blue-200 dark:bg-blue-900/40 dark:text-blue-300 dark:border-blue-700",
  "Education":           "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/40 dark:text-amber-300 dark:border-amber-700",
  "Rent":                "bg-orange-100 text-orange-700 border-orange-200 dark:bg-orange-900/40 dark:text-orange-300 dark:border-orange-700",
  "Rent Received":       "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/40 dark:text-amber-300 dark:border-amber-700",
  "Honorarium / Consulting": "bg-green-100 text-green-700 border-green-200 dark:bg-green-900/40 dark:text-green-300 dark:border-green-700",
  "Business / Side Income":  "bg-teal-100 text-teal-700 border-teal-200 dark:bg-teal-900/40 dark:text-teal-300 dark:border-teal-700",
  "Interest Income":     "bg-cyan-100 text-cyan-700 border-cyan-200 dark:bg-cyan-900/40 dark:text-cyan-300 dark:border-cyan-700",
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
  /** "Not my money" tagging — only enabled when counterparties are provided. */
  nature?: string | null;
  counterpartyId?: string | null;
  counterparties?: { id: string; name: string }[];
  onChanged?: () => void;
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

function NaturePanel({
  nature,
  counterpartyId,
  counterparties,
  saving,
  onSave,
  onClear,
}: {
  nature: string | null;
  counterpartyId: string | null;
  counterparties: { id: string; name: string }[];
  saving: boolean;
  onSave: (nature: string, counterpartyId: string | null, name: string | null) => void;
  onClear: () => void;
}) {
  const [selectedNature, setSelectedNature] = useState(nature ?? "reimbursement");
  const [selectedCp, setSelectedCp] = useState(counterpartyId ?? "");
  const [newName, setNewName] = useState("");

  const usingNew = selectedCp === "__new__";
  const canSave = usingNew ? newName.trim().length > 0 : selectedNature.length > 0;

  return (
    <div className="p-3 space-y-3">
      <div>
        <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-widest mb-1">What is it?</p>
        <select
          value={selectedNature}
          onChange={e => setSelectedNature(e.target.value)}
          className="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
          disabled={saving}
        >
          {NATURE_OPTIONS.map(o => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
      </div>

      <div>
        <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-widest mb-1">Who?</p>
        <select
          value={selectedCp}
          onChange={e => setSelectedCp(e.target.value)}
          className="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
          disabled={saving}
        >
          <option value="">— no name (just exclude) —</option>
          {counterparties.map(c => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
          <option value="__new__">＋ New person…</option>
        </select>
        {usingNew && (
          <input
            value={newName}
            onChange={e => setNewName(e.target.value)}
            placeholder="Name (e.g. Rahul, Sister)"
            className="mt-1.5 w-full rounded-md border bg-background px-2 py-1.5 text-sm"
            disabled={saving}
          />
        )}
      </div>

      <div className="flex items-center gap-2 pt-1">
        <button
          onClick={() => onSave(
            selectedNature,
            usingNew || !selectedCp ? null : selectedCp,
            usingNew ? newName.trim() : null,
          )}
          disabled={saving || !canSave}
          className="flex-1 rounded-md bg-primary px-2 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-50"
        >
          {saving ? "…" : "Save"}
        </button>
        {nature && (
          <button
            onClick={onClear}
            disabled={saving}
            className="rounded-md border px-2 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted"
          >
            Not theirs
          </button>
        )}
      </div>
    </div>
  );
}

export function CategoryEdit({
  txnId, category, userCategory, usedCategories = [], inline = false,
  nature = null, counterpartyId = null, counterparties, onChanged,
}: Props) {
  const [committed, setCommitted] = useState<string | null>(userCategory ?? category);
  const [isUserSet, setIsUserSet]  = useState(!!userCategory);
  const [currentNature, setCurrentNature] = useState<string | null>(nature);
  const [currentCpId, setCurrentCpId] = useState<string | null>(counterpartyId);
  const [composing, setComposing] = useState(false);
  const [open, setOpen]            = useState(false);
  const [saving, setSaving]        = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const canTagNature = !!counterparties;

  async function save(value: string) {
    const trimmed = value.trim();
    if (!trimmed) return;
    setSaving(true);
    setOpen(false);
    try {
      await api.transactions.updateCategory(txnId, trimmed);
      setCommitted(trimmed);
      setIsUserSet(true);
      setCurrentNature(null); // picking a real category clears "not my money"
      setCurrentCpId(null);
      onChanged?.();
    } finally {
      setSaving(false);
    }
  }

  async function saveNature(natureValue: string, cpId: string | null, name: string | null) {
    setSaving(true);
    setOpen(false);
    try {
      await api.transactions.updateNature(txnId, {
        nature: natureValue,
        counterparty_id: cpId,
        counterparty_name: name,
      });
      setCurrentNature(natureValue);
      setCurrentCpId(cpId);
      setCommitted(null);
      setComposing(false);
      onChanged?.();
    } finally {
      setSaving(false);
    }
  }

  async function clearNature() {
    setSaving(true);
    setOpen(false);
    try {
      await api.transactions.updateNature(txnId, { nature: null });
      setCurrentNature(null);
      setCurrentCpId(null);
      setComposing(false);
      onChanged?.();
    } finally {
      setSaving(false);
    }
  }

  const colors = committed ? (CAT_COLORS[committed] ?? "bg-gray-100 text-gray-600 border-gray-200 dark:bg-gray-800/60 dark:text-gray-400 dark:border-gray-600") : null;
  const natureLabel = currentNature ? (NATURE_LABELS[currentNature] ?? currentNature) : null;
  const cpName = currentCpId ? counterparties?.find(c => c.id === currentCpId)?.name : null;

  const panelBody = composing ? (
    <NaturePanel
      nature={currentNature}
      counterpartyId={currentCpId}
      counterparties={counterparties ?? []}
      saving={saving}
      onSave={saveNature}
      onClear={clearNature}
    />
  ) : (
    <>
      <CategoryPicker committed={committed} saving={saving} usedCategories={usedCategories} onSave={save} />
      {canTagNature && (
        <button
          onClick={() => setComposing(true)}
          className="w-full border-t px-3 py-2 text-left text-xs font-medium text-primary hover:bg-accent"
        >
          {currentNature ? "Change “not my money”…" : "Not my money…"}
        </button>
      )}
    </>
  );

  // Inline mode: always-visible picker (used in the expanded detail panel)
  if (inline) {
    return (
      <div className="rounded-lg border bg-popover text-popover-foreground overflow-hidden">
        {panelBody}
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
        title={currentNature
          ? `${natureLabel}${cpName ? ` · ${cpName}` : ""} — click to change`
          : committed ? `${committed} — click to change` : "Click to assign category"}
      >
        {currentNature ? (
          <span className="inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap cursor-pointer transition-opacity hover:opacity-80 bg-purple-100 text-purple-700 border-purple-200 dark:bg-purple-900/40 dark:text-purple-300 dark:border-purple-700">
            {saving ? "…" : (cpName ? `${natureLabel} · ${cpName}` : natureLabel)}
            <ChevronDown className="h-3 w-3 opacity-40" />
          </span>
        ) : committed ? (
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
        onOpenChange={(next) => { setOpen(next); if (!next) setComposing(false); }}
        anchorRef={triggerRef}
        panelId={`cat-panel-${txnId}`}
        title={composing ? "Not my money" : "Category"}
        width={240}
        estimatedHeight={composing ? 300 : DROPDOWN_HEIGHT + 40}
      >
        {panelBody}
      </FloatingPanel>
    </>
  );
}
