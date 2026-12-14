"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ChevronDown, ChevronRight, Copy, Check, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { api, type IngestEvent } from "@/lib/api";

const STATUS_BADGE: Record<string, { label: string; variant: "default" | "secondary" | "destructive" | "outline" }> = {
  inserted:           { label: "Inserted",     variant: "default" },
  bill_created:       { label: "Bill created",  variant: "default" },
  merged:             { label: "Merged",        variant: "default" },
  reconciled:         { label: "Reconciled",    variant: "default" },
  duplicate:          { label: "Duplicate",     variant: "secondary" },
  already_processed:  { label: "Seen",          variant: "secondary" },
  skipped:            { label: "Not parsed",    variant: "destructive" },
  unresolved_account: { label: "No account",    variant: "destructive" },
  error:              { label: "Error",         variant: "destructive" },
};

const CHANNEL_BADGE: Record<string, string> = {
  sms:   "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  email: "bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300",
};

function fmtTs(ts: string | null) {
  if (!ts) return "—";
  try {
    const d = new Date(ts.endsWith("Z") || ts.includes("+") ? ts : ts + "Z");
    return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  } catch { return ts; }
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  function copy() {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  }
  return (
    <button
      onClick={copy}
      className="ml-2 inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium border border-input hover:bg-accent transition-colors"
    >
      {copied ? <><Check className="h-3 w-3" /> Copied</> : <><Copy className="h-3 w-3" /> Copy</>}
    </button>
  );
}

export function ActivityRow({ event }: { event: IngestEvent }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [retryStatus, setRetryStatus] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);
  const effectiveStatus = retryStatus ?? event.status;
  const badge   = STATUS_BADGE[effectiveStatus] ?? { label: effectiveStatus, variant: "outline" as const };
  const hasBody = !!event.raw_body;
  const isFailure = ["skipped", "unresolved_account", "error"].includes(effectiveStatus);

  async function handleRetry(e: React.MouseEvent) {
    e.stopPropagation();
    setRetrying(true);
    setRetryError(null);
    try {
      const res = await api.ingest.retryEvent(event.id);
      setRetryStatus(res.status);
      router.refresh();
    } catch (err) {
      setRetryError(err instanceof Error ? err.message : "Retry failed");
    } finally {
      setRetrying(false);
    }
  }

  const detail = event.channel === "email"
    ? event.subject ?? event.sender ?? "—"
    : event.bank
      ? `${event.bank}${event.last4 ? ` ••${event.last4}` : ""}${event.direction ? ` · ${event.direction}` : ""}${event.amount ? ` ₹${Number(event.amount).toLocaleString("en-IN")}` : ""}`
      : event.sender ?? "—";

  return (
    <>
      <tr
        className={`border-b last:border-0 align-top ${hasBody ? "cursor-pointer hover:bg-muted/40" : ""}`}
        onClick={hasBody ? () => setOpen(!open) : undefined}
      >
        <td className="py-2 pr-3 text-xs text-muted-foreground whitespace-nowrap">
          {fmtTs(event.received_at ?? event.processed_at)}
          {event.received_at && event.received_at !== event.processed_at && (
            <span className="block text-[10px] opacity-50">synced {fmtTs(event.processed_at)}</span>
          )}
        </td>
        <td className="py-2 pr-3">
          <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${CHANNEL_BADGE[event.channel] ?? ""}`}>
            {event.channel}
          </span>
        </td>
        <td className="py-2 pr-3 text-xs max-w-[14rem] truncate">{event.sender ?? "—"}</td>
        <td className="py-2 pr-3 text-xs max-w-[18rem] truncate">
          {detail}
          {event.error && <span className="block text-[10px] text-destructive truncate">{event.error}</span>}
        </td>
        <td className="py-2">
          <div className="flex items-center gap-1">
            <Badge variant={badge.variant} className="text-xs whitespace-nowrap">{badge.label}</Badge>
            {isFailure && (
              <button
                onClick={handleRetry}
                disabled={retrying}
                title="Retry this event"
                className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium border border-input hover:bg-accent disabled:opacity-50"
              >
                <RefreshCw className={`h-2.5 w-2.5 ${retrying ? "animate-spin" : ""}`} />
                Retry
              </button>
            )}
            {hasBody && (
              isFailure
                ? <span className="text-[10px] text-muted-foreground">{open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}</span>
                : null
            )}
          </div>
          {retryError && <span className="block text-[10px] text-destructive mt-0.5">{retryError}</span>}
        </td>
      </tr>
      {open && event.raw_body && (
        <tr className="border-b last:border-0">
          <td colSpan={5} className="pb-3 pt-0 px-2">
            <div className="rounded-md bg-muted/60 border border-input p-3">
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Raw message</span>
                <CopyButton text={event.raw_body} />
              </div>
              <pre className="text-[11px] leading-relaxed whitespace-pre-wrap break-all font-mono text-foreground/80 max-h-48 overflow-y-auto">
                {event.raw_body}
              </pre>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
