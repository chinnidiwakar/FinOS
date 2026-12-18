"use client";

import { useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { ChevronDown, ChevronUp, Coins, DollarSign, Euro, IndianRupee, Pencil, PoundSterling, Trash2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { BankBadge } from "@/components/bank-badge";
import { CategoryEdit } from "@/components/category-edit";
import { NoteEdit } from "@/components/note-edit";
import { AddTransactionDialog } from "@/app/(app)/transactions/add-transaction-dialog";
import { formatDate, formatINR, formatTime } from "@/lib/utils";
import { api, type Holding, type Transaction } from "@/lib/api";

interface AccountInfo {
  nickname: string;
  institution: string | null;
  display: string | null;
}

interface Props {
  transactions: Transaction[];
  accountMap: Record<string, AccountInfo>;
  usedCategories: string[];
  counterparties?: { id: string; name: string }[];
  holdings?: Holding[];
}

function amountColorClass(amt: number, t: Transaction) {
  if (amt < 0) return "text-destructive";
  if (amt === 0 || t.txn_type === "cc_payment") return "text-muted-foreground";
  return "text-green-600 dark:text-green-400";
}

const FOREX_TAG_RE = /^\[([A-Z]{3})\s+([\d,]+(?:\.\d+)?)\]\s*([\s\S]*)$/;

function parseForex(descriptionRaw: string): { currency: string; fxAmount: string; cleanDesc: string } | null {
  const m = FOREX_TAG_RE.exec(descriptionRaw);
  if (!m) return null;
  return { currency: m[1], fxAmount: m[2], cleanDesc: m[3] || descriptionRaw };
}

function getForexInfo(t: Transaction): { currency: string; fxAmount: string; cleanDesc: string } | null {
  const parsed = parseForex(t.description_raw);
  const typed = t as Transaction & { fx_currency?: string | null; fx_amount?: string | number | null };
  if (typed.fx_currency && typed.fx_amount != null) {
    return {
      currency: typed.fx_currency,
      fxAmount: String(typed.fx_amount),
      cleanDesc: parsed?.cleanDesc ?? t.description_raw,
    };
  }
  return parsed;
}

function CurrencyIcon({ currency, className = "h-3 w-3" }: { currency: string; className?: string }) {
  switch (currency) {
    case "USD":
      return <DollarSign className={className} />;
    case "EUR":
      return <Euro className={className} />;
    case "GBP":
      return <PoundSterling className={className} />;
    case "INR":
      return <IndianRupee className={className} />;
    default:
      return <Coins className={className} />;
  }
}

function AmountDisplay({ t, amt }: { t: Transaction; amt: number }) {
  const fx = getForexInfo(t);
  if (!fx) {
    return (
      <span className={`font-mono font-semibold ${amountColorClass(amt, t)}`}>
        {formatINR(Math.abs(amt))}
      </span>
    );
  }

  const realized = Math.abs(amt) > 0;
  return (
    <div className="inline-flex flex-col items-end gap-0.5">
      <span className={`inline-flex items-center gap-1 font-mono font-semibold ${realized ? amountColorClass(amt, t) : "text-amber-600 dark:text-amber-400"}`}>
        <CurrencyIcon currency={fx.currency} className="h-3.5 w-3.5 shrink-0" />
        <span>{fx.fxAmount}</span>
        <span className="text-[10px] font-sans font-semibold px-1 py-0.2 rounded bg-muted text-muted-foreground">
          {fx.currency}
        </span>
      </span>
      {realized ? (
        <span className="inline-flex items-center gap-0.5 text-[11px] font-mono text-muted-foreground">
          <IndianRupee className="h-2.5 w-2.5" />
          <span>{formatINR(Math.abs(amt)).replace(/^₹/, "")}</span>
          <span className="text-[9px] font-sans ml-0.5">INR</span>
        </span>
      ) : (
        <span className="inline-flex items-center gap-0.5 text-[11px] text-muted-foreground/80 italic">
          <IndianRupee className="h-2.5 w-2.5" />
          <span>—</span>
          <span className="text-[9px] not-italic ml-0.5">INR pending</span>
        </span>
      )}
    </div>
  );
}

function TxnSignals({ t }: { t: Transaction }) {
  const tags: { label: string; className: string }[] = [];
  if (t.needs_review)
    tags.push({ label: "⚑ Review category", className: "bg-amber-50 text-amber-700 border-amber-300 dark:bg-amber-900/30 dark:text-amber-400 dark:border-amber-700" });
  if (t.txn_type === "transfer")
    tags.push({ label: "↔ Transfer", className: "bg-muted text-muted-foreground border" });
  if (t.txn_type === "cc_payment")
    tags.push({ label: "💳 CC bill", className: "bg-muted text-muted-foreground border" });
  if (t.source === "sms")
    tags.push({ label: "SMS", className: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/30 dark:text-amber-400 dark:border-amber-700" });
  if (t.source === "email")
    tags.push({ label: "Email", className: "bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-900/30 dark:text-purple-400 dark:border-purple-700" });
  if (t.source === "manual")
    tags.push({ label: "Manual", className: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-400 dark:border-emerald-700" });
  if (t.observation_count > 1)
    tags.push({ label: `🔗 ${t.observation_count} sources`, className: "bg-blue-50 text-blue-600 border-blue-200 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700" });
  if (!tags.length) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {tags.map(tag => (
        <span key={tag.label} className={`text-[10px] px-1.5 py-0.5 rounded border ${tag.className}`}>{tag.label}</span>
      ))}
    </div>
  );
}

// ── Expanded detail panel ─────────────────────────────────────────────────────

function DetailPanel({ t, usedCategories, counterparties, holdings, onCollapse, onNoteChange }: { t: Transaction; usedCategories: string[]; counterparties?: { id: string; name: string }[]; holdings?: Holding[]; onCollapse: () => void; onNoteChange: (note: string | null) => void }) {
  const router = useRouter();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [delError, setDelError] = useState<string | null>(null);
  const meta: string[] = [];
  if (t.txn_ref) meta.push(`Ref: ${t.txn_ref}`);
  meta.push(`Source: ${t.source}`);
  meta.push(`Confidence: ${t.confidence}`);
  if (t.is_pending) meta.push("Pending");
  if (t.observation_count > 1) meta.push(`${t.observation_count} observations`);

  async function handleDelete() {
    setDeleting(true);
    setDelError(null);
    try {
      await api.transactions.delete(t.id);
      router.refresh();
    } catch (err) {
      setDelError(err instanceof Error ? err.message : "Failed to delete");
      setDeleting(false);
    }
  }

  return (
    <div className="border-l-2 border-primary/30 ml-1 pl-4 space-y-5">
      {/* Raw description */}
      <div>
        <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-widest mb-1">Full description</p>
        <p className="text-sm break-words text-foreground/80">{t.description_raw}</p>
        {meta.length > 0 && (
          <p className="text-xs text-muted-foreground mt-1">{meta.join(" · ")}</p>
        )}
        <div className="mt-2"><TxnSignals t={t} /></div>
      </div>

      <div className="border-t" />

      {/* Category */}
      <div>
        <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-widest mb-2">Category</p>
        <CategoryEdit
          txnId={t.id}
          category={t.category}
          userCategory={t.user_category}
          usedCategories={usedCategories}
          counterparties={counterparties}
          nature={t.nature}
          counterpartyId={t.counterparty_id}
          inline
        />
      </div>

      {/* Note */}
      <div>
        <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-widest mb-2">Note</p>
        <NoteEdit txnId={t.id} notes={t.notes} inline onChange={onNoteChange} />
      </div>

      {/* Collapse + manual-only Edit/Delete actions */}
      <div className="flex flex-wrap items-center gap-3">
        <button
          onClick={onCollapse}
          className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          <ChevronUp className="h-3.5 w-3.5" />
          Collapse
        </button>
        {t.source === "manual" && (
          <>
            {holdings && (
              <AddTransactionDialog
                holdings={holdings}
                initialTxn={t}
                trigger={
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
                  >
                    <Pencil className="h-3 w-3" /> Edit
                  </button>
                }
              />
            )}
            {!confirmDelete ? (
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                className="inline-flex items-center gap-1 text-xs text-destructive/80 hover:text-destructive transition-colors"
              >
                <Trash2 className="h-3 w-3" /> Delete
              </button>
            ) : (
              <span className="inline-flex items-center gap-2 text-xs">
                <button
                  type="button"
                  disabled={deleting}
                  onClick={handleDelete}
                  className="font-medium text-destructive hover:underline disabled:opacity-50"
                >
                  {deleting ? "Deleting…" : "Confirm delete"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete(false)}
                  className="text-muted-foreground hover:text-foreground"
                >
                  Cancel
                </button>
              </span>
            )}
            {delError && <span className="text-xs text-destructive">{delError}</span>}
          </>
        )}
      </div>
    </div>
  );
}

// ── Mobile card list ──────────────────────────────────────────────────────────

function MobileRow({ t, acct, expanded, onToggle, usedCategories, counterparties, holdings }: {
  t: Transaction;
  acct: AccountInfo | undefined;
  expanded: boolean;
  onToggle: () => void;
  usedCategories: string[];
  counterparties?: { id: string; name: string }[];
  holdings?: Holding[];
}) {
  const [currentNote, setCurrentNote] = useState(t.notes);
  const amt = parseFloat(t.amount);
  const fx = getForexInfo(t);
  const rawDesc = fx ? fx.cleanDesc : t.description_raw;
  const primaryDesc = (t.source === "email" && t.merchant_clean) ? t.merchant_clean : rawDesc;
  const secondaryDesc = primaryDesc !== rawDesc ? rawDesc : (t.merchant_clean && t.merchant_clean !== rawDesc ? t.merchant_clean : null);

  return (
    <div>
      {/* Card body — NOT a button, so CategoryEdit badge is tappable */}
      <div className="p-4 space-y-2">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-sm truncate">{primaryDesc}</p>
            {secondaryDesc && (
              <p className="text-xs text-muted-foreground truncate">{secondaryDesc}</p>
            )}
          </div>
          <div className="shrink-0 text-sm">
            <AmountDisplay t={t} amt={amt} />
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 text-xs text-muted-foreground">
          <span className="whitespace-nowrap">
            {formatDate(t.txn_date)}{t.txn_time && <> · {formatTime(t.txn_time)}</>}
          </span>
          <div className="flex items-center gap-1.5 min-w-0">
            <BankBadge institution={acct?.institution ?? null} />
            <span className="font-mono truncate">{acct?.display ?? acct?.nickname ?? "—"}</span>
          </div>
        </div>

        {/* Category badge + note preview (only when collapsed) */}
        {!expanded && (
          <div className="flex items-center gap-2 flex-wrap">
            <CategoryEdit
              txnId={t.id}
              category={t.category}
              userCategory={t.user_category}
              usedCategories={usedCategories}
              counterparties={counterparties}
              nature={t.nature}
              counterpartyId={t.counterparty_id}
            />
            {currentNote && (
              <span className="text-xs text-muted-foreground italic line-clamp-1">📝 {currentNote}</span>
            )}
          </div>
        )}
        {!expanded && <TxnSignals t={t} />}
      </div>

      {/* Expand/collapse strip */}
      <button
        onClick={onToggle}
        className={`w-full flex items-center justify-center gap-1.5 py-2 text-xs transition-colors border-t ${
          expanded
            ? "bg-primary/5 text-primary border-primary/20 hover:bg-primary/10"
            : "text-muted-foreground hover:text-foreground hover:bg-muted/40"
        }`}
      >
        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        {expanded ? "Hide details" : "Show details"}
      </button>

      {/* Expanded detail */}
      {expanded && (
        <div className="px-4 py-4 bg-muted/10">
          <DetailPanel t={t} usedCategories={usedCategories} counterparties={counterparties} holdings={holdings} onCollapse={onToggle} onNoteChange={setCurrentNote} />
        </div>
      )}
    </div>
  );
}

function MobileList({ transactions, accountMap, usedCategories, counterparties, holdings }: Props) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const toggle = useCallback((id: string) => setExpandedId(prev => prev === id ? null : id), []);

  return (
    <Card className="sm:hidden">
      <CardContent className="p-0 divide-y">
        {transactions.map(t => (
          <MobileRow
            key={t.id}
            t={t}
            acct={accountMap[t.account_id]}
            expanded={expandedId === t.id}
            onToggle={() => toggle(t.id)}
            usedCategories={usedCategories}
            counterparties={counterparties}
            holdings={holdings}
          />
        ))}
      </CardContent>
    </Card>
  );
}

// ── Desktop table ─────────────────────────────────────────────────────────────

function DesktopRow({ t, acct, expanded, onToggle, usedCategories, counterparties, holdings }: {
  t: Transaction;
  acct: AccountInfo | undefined;
  expanded: boolean;
  onToggle: () => void;
  usedCategories: string[];
  counterparties?: { id: string; name: string }[];
  holdings?: Holding[];
}) {
  const [currentNote, setCurrentNote] = useState(t.notes);
  const amt = parseFloat(t.amount);
  const fx = getForexInfo(t);
  const rawDesc = fx ? fx.cleanDesc : t.description_raw;
  const primaryDesc = (t.source === "email" && t.merchant_clean) ? t.merchant_clean : rawDesc;
  const secondaryDesc = primaryDesc !== rawDesc ? rawDesc : (t.merchant_clean && t.merchant_clean !== rawDesc ? t.merchant_clean : null);

  return (
    <>
      <tr className={`border-b hover:bg-muted/20 ${expanded ? "bg-muted/10 border-b-0" : ""}`}>
        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap text-xs">
          {formatDate(t.txn_date)}
          {t.txn_time && <div className="text-[11px] opacity-70">{formatTime(t.txn_time)}</div>}
        </td>

        <td className="px-4 py-3 whitespace-nowrap">
          <div className="flex items-center gap-1.5">
            <BankBadge institution={acct?.institution ?? null} />
            <span className="text-xs font-mono text-muted-foreground">
              {acct?.display ?? acct?.nickname ?? "—"}
            </span>
          </div>
        </td>

        <td className="px-4 py-3 max-w-xs">
          <p className="truncate" title={t.description_raw}>{primaryDesc}</p>
          {secondaryDesc && (
            <p className="text-xs text-muted-foreground truncate">{secondaryDesc}</p>
          )}
          {currentNote && (
            <p className="text-xs text-muted-foreground italic truncate mt-0.5">📝 {currentNote}</p>
          )}
          {!expanded && <div className="mt-0.5"><TxnSignals t={t} /></div>}
        </td>

        <td className="px-4 py-3">
          <CategoryEdit
            txnId={t.id}
            category={t.category}
            userCategory={t.user_category}
            usedCategories={usedCategories}
            counterparties={counterparties}
            nature={t.nature}
            counterpartyId={t.counterparty_id}
          />
        </td>

        <td className="px-4 py-3 text-right">
          <AmountDisplay t={t} amt={amt} />
        </td>

        <td className="pr-3 py-3 text-center">
          <button
            onClick={onToggle}
            className={`p-1 rounded transition-colors ${
              expanded
                ? "text-primary bg-primary/10 hover:bg-primary/20"
                : "text-muted-foreground hover:text-foreground hover:bg-muted"
            }`}
            title={expanded ? "Collapse" : "Show details"}
          >
            {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
        </td>
      </tr>

      {expanded && (
        <tr className="border-b bg-muted/5">
          <td colSpan={6} className="px-6 py-5">
            <DetailPanel t={t} usedCategories={usedCategories} counterparties={counterparties} holdings={holdings} onCollapse={onToggle} onNoteChange={setCurrentNote} />
          </td>
        </tr>
      )}
    </>
  );
}

function DesktopTable({ transactions, accountMap, usedCategories, counterparties, holdings }: Props) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const toggle = useCallback((id: string) => setExpandedId(prev => prev === id ? null : id), []);

  return (
    <Card className="hidden sm:block">
      <CardContent className="p-0">
        {transactions.length === 0 ? (
          <p className="text-sm text-muted-foreground py-12 text-center">No transactions found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[640px]">
              <thead>
                <tr className="border-b bg-muted/40">
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground w-28">Date</th>
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground w-32">Account</th>
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground">Description</th>
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground w-44">Category</th>
                  <th className="px-4 py-3 text-right font-medium text-muted-foreground w-28">Amount</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {transactions.map(t => (
                  <DesktopRow
                    key={t.id}
                    t={t}
                    acct={accountMap[t.account_id]}
                    expanded={expandedId === t.id}
                    onToggle={() => toggle(t.id)}
                    usedCategories={usedCategories}
                    counterparties={counterparties}
                    holdings={holdings}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}


export function TransactionList(props: Props) {
  return (
    <>
      <MobileList {...props} />
      <DesktopTable {...props} />
    </>
  );
}
