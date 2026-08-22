import { CalendarClock, AlertTriangle, CheckCircle2 } from "lucide-react";
import { getServerApi } from "@/lib/api/server";
import type { Bill, BillDisplayStatus } from "@/lib/api";
import { BILL_CATEGORIES, categoryOf } from "@/lib/bill-categories";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatINR, formatDate, formatRelativeTime } from "@/lib/utils";
import { BillRowActions, AddBillForm } from "./bill-actions";
import { CategorySection } from "./category-section";
import { ApiOfflineNotice } from "@/components/api-offline-notice";

export const dynamic = "force-dynamic";

const STATUS_STYLE: Record<BillDisplayStatus, { label: string; cls: string }> = {
  overdue:   { label: "Overdue",  cls: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300" },
  due_soon:  { label: "Due soon", cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300" },
  upcoming:  { label: "Upcoming", cls: "bg-muted text-muted-foreground" },
  paid:      { label: "Paid",     cls: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300" },
  dismissed: { label: "Dismissed",cls: "bg-muted text-muted-foreground" },
};

const PAID_VIA_LABEL: Record<string, string> = {
  bank_transaction: "auto-matched to a transaction",
  amazon_pay: "auto-detected via Amazon Pay",
  manual: "marked manually",
};

// Display-status priority within a section — most actionable first.
const STATUS_ORDER: Record<BillDisplayStatus, number> = {
  overdue: 0, due_soon: 1, upcoming: 2, paid: 3, dismissed: 4,
};

function dueLabel(b: Bill): string {
  const d = b.days_until_due;
  if (d < 0) return `${Math.abs(d)}d overdue`;
  if (d === 0) return "due today";
  if (d === 1) return "due tomorrow";
  return `in ${d}d`;
}

/** Splits "Biller Name ••1234567" so the account ref renders muted, separate from the biller name. */
function BillerLabel({ biller }: { biller: string }) {
  const m = biller.match(/^(.*?)(\s*••.+)$/);
  if (!m) return <span className="truncate">{biller}</span>;
  return (
    <span className="truncate">
      {m[1]}
      <span className="text-muted-foreground font-normal">{m[2]}</span>
    </span>
  );
}

function BillRow({ bill }: { bill: Bill }) {
  const style = STATUS_STYLE[bill.display_status];
  const overdue = bill.display_status === "overdue";
  return (
    <div className="flex flex-col gap-2 border-b last:border-0 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-3">
      <div className="min-w-0">
        <div className="text-sm font-medium"><BillerLabel biller={bill.biller} /></div>
        <div className="text-xs text-muted-foreground flex flex-col gap-0.5">
          <span>
            {bill.statement_period ? `${bill.statement_period} · ` : ""}Due {formatDate(bill.due_date)}
            {bill.status !== "paid" && bill.status !== "dismissed" ? ` · ${dueLabel(bill)}` : ""}
          </span>
          {bill.status === "paid" && bill.paid_at && (
            <span className="flex items-center gap-1">
              <CheckCircle2 className="h-3 w-3 text-emerald-600 dark:text-emerald-400 shrink-0" aria-hidden="true" />
              Paid {formatDate(bill.paid_at)} · {PAID_VIA_LABEL[bill.paid_via ?? ""] ?? "marked manually"}
            </span>
          )}
        </div>
      </div>
      <div className="flex flex-col items-end gap-2 sm:flex-row sm:items-center sm:justify-end sm:gap-4 sm:shrink-0">
        <div className="flex items-center gap-3 sm:gap-4">
          <div className="text-right">
            <div className={`text-base font-semibold ${overdue ? "text-red-700 dark:text-red-400" : ""}`}>
              {formatINR(parseFloat(bill.amount_due))}
            </div>
            {bill.min_due && (
              <div className="text-[10px] text-muted-foreground">min {formatINR(parseFloat(bill.min_due))}</div>
            )}
          </div>
          <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${style.cls}`}>
            {style.label}
          </span>
        </div>
        <BillRowActions bill={bill} />
      </div>
    </div>
  );
}

function sortForSection(bills: Bill[]): Bill[] {
  return [...bills].sort((a, b) => {
    const so = STATUS_ORDER[a.display_status] - STATUS_ORDER[b.display_status];
    if (so !== 0) return so;
    return a.due_date < b.due_date ? -1 : a.due_date > b.due_date ? 1 : 0;
  });
}

export default async function BillsPage() {
  const api = await getServerApi();
  let bills: Bill[] = [];
  try {
    bills = await api.bills.list();
  } catch {
    return <ApiOfflineNotice />;
  }

  let digest: string | null = null;
  try {
    digest = (await api.bills.digest()).text;
  } catch {
    // non-fatal — page works fine without the digest line
  }

  // Anything still open needs a decision (Paid/Dismiss) and belongs up top,
  // regardless of category — that's the whole point of a bills page.
  const due = sortForSection(bills.filter(b => b.status === "open"));
  const overdueCount = due.filter(b => b.display_status === "overdue").length;

  // Once settled (paid or dismissed) a bill has nothing left to act on —
  // it's just history, so it only shows up in its category section below.
  const historical = bills.filter(b => b.status !== "open");
  const grouped = new Map<string, Bill[]>(BILL_CATEGORIES.map(c => [c.value, []]));
  for (const b of historical) grouped.get(categoryOf(b))!.push(b);

  const lastChecked = bills.reduce<string | null>(
    (latest, b) => (!latest || b.updated_at > latest ? b.updated_at : latest), null
  );

  return (
    <div className="space-y-6 max-w-3xl">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-xl font-semibold tracking-tight flex items-center gap-2">
            <CalendarClock className="h-5 w-5" aria-hidden="true" /> Bills &amp; Reminders
          </h1>
          <p className="text-sm text-muted-foreground">
            What&apos;s due needs a look; settled bills live in their category below.
            {lastChecked && <span className="ml-1">· checked {formatRelativeTime(lastChecked)}</span>}
          </p>
          {digest && <p className="text-sm text-muted-foreground mt-1 italic">{digest}</p>}
        </div>
        <AddBillForm />
      </div>

      {bills.length === 0 && (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No bills yet. Add one manually, or connect Gmail to detect them automatically.
          </CardContent>
        </Card>
      )}

      {due.length > 0 ? (
        <Card className={overdueCount > 0 ? "border-red-500/30 bg-red-50/50 dark:bg-red-950/20" : undefined}>
          <CardHeader className="pb-2">
            <CardTitle className={`text-sm flex items-center gap-2 ${overdueCount > 0 ? "text-red-700 dark:text-red-300" : ""}`}>
              <AlertTriangle className="h-4 w-4" aria-hidden="true" /> Due ({due.length})
              {overdueCount > 0 && (
                <span className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300">
                  {overdueCount} overdue
                </span>
              )}
            </CardTitle>
          </CardHeader>
          <CardContent>{due.map(b => <BillRow key={b.id} bill={b} />)}</CardContent>
        </Card>
      ) : bills.length > 0 && (
        <Card>
          <CardContent className="py-6 text-center text-sm text-muted-foreground flex items-center justify-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" /> All caught up — nothing due right now.
          </CardContent>
        </Card>
      )}

      {BILL_CATEGORIES.map(({ value, label, icon: Icon }) => {
        const list = grouped.get(value) ?? [];
        if (list.length === 0) return null;
        return (
          <CategorySection
            key={value} label={label} count={list.length} defaultOpen={false}
            icon={<Icon className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
          >
            {sortForSection(list).map(b => <BillRow key={b.id} bill={b} />)}
          </CategorySection>
        );
      })}
    </div>
  );
}
