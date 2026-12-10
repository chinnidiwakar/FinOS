import Link from "next/link";
import { Activity, AlertTriangle, Mail, MessageSquare } from "lucide-react";
import { getServerApi } from "@/lib/api/server";
import type { IngestEvent, UnsupportedSender } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollHint } from "@/components/ui/scroll-hint";
import { ReconcileButton } from "@/components/holdings/reconcile-button";
import { ActivityRow } from "./activity-row";

export const dynamic = "force-dynamic";

function fmtTs(ts: string | null) {
  if (!ts) return "—";
  try {
    const d = new Date(ts.endsWith("Z") || ts.includes("+") ? ts : ts + "Z");
    return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  } catch { return ts; }
}

const CHANNEL_ICON: Record<string, React.ReactNode> = {
  sms:   <MessageSquare className="h-3.5 w-3.5 inline-block mr-1" />,
  email: <Mail className="h-3.5 w-3.5 inline-block mr-1" />,
};

const CLASSIFICATION_LABEL: Record<string, string> = {
  unrouted:     "Build parser",
  parser_drift: "Format changed",
  noise:        "Noise",
};
const CLASSIFICATION_CLASS: Record<string, string> = {
  unrouted:     "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  parser_drift: "bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-300",
  noise:        "bg-muted text-muted-foreground",
};

function UnsupportedCard({ items }: { items: UnsupportedSender[] }) {
  if (items.length === 0) return null;
  const candidateCount = items.filter(s => s.parser_candidate).length;
  return (
    <Card className="border-amber-500/30 bg-amber-50/50 dark:bg-amber-950/20">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base text-amber-700 dark:text-amber-400">
          <AlertTriangle className="h-4 w-4" />
          Needs attention
          <Badge variant="outline" className="ml-auto text-amber-700 border-amber-500/40">
            {candidateCount > 0
              ? `${candidateCount} parser gap${candidateCount > 1 ? "s" : ""}`
              : `${items.length} unsupported sender${items.length > 1 ? "s" : ""}`}
          </Badge>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-xs text-muted-foreground mb-3">
          Rows with a <strong>Build parser</strong> or <strong>Format changed</strong> badge have{" "}
          enough transaction-signal failures to act on. Add a parser in{" "}
          <code className="text-[11px] bg-muted px-1 rounded">parsers/email_parser.py</code> or{" "}
          <code className="text-[11px] bg-muted px-1 rounded">parsers/sms_parser.py</code>.
        </p>
        <ScrollHint />
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-muted-foreground border-b">
                <th className="pb-1.5 pr-3 font-medium">Ch</th>
                <th className="pb-1.5 pr-3 font-medium">Sender</th>
                <th className="pb-1.5 pr-3 font-medium text-right">Count</th>
                <th className="pb-1.5 pr-3 font-medium">Signal</th>
                <th className="pb-1.5 font-medium">Last seen</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s, i) => (
                <tr key={i} className={`border-b last:border-0 align-top ${s.parser_candidate ? "" : "opacity-50"}`}>
                  <td className="py-2 pr-3 text-xs capitalize">{CHANNEL_ICON[s.channel]}{s.channel}</td>
                  <td className="py-2 pr-3 text-xs font-mono break-all">
                    {s.sender}
                    {s.parser_candidate && (
                      <span className={`ml-2 inline-block px-1.5 py-0.5 rounded text-[10px] font-semibold ${CLASSIFICATION_CLASS[s.classification] ?? CLASSIFICATION_CLASS.noise}`}>
                        {CLASSIFICATION_LABEL[s.classification] ?? s.classification}
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-xs tabular-nums text-right font-medium">{s.count}</td>
                  <td className="py-2 pr-3 text-[11px] text-muted-foreground font-mono max-w-[160px] truncate">{s.txn_signal ?? "—"}</td>
                  <td className="py-2 text-xs text-muted-foreground whitespace-nowrap">{fmtTs(s.last_seen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

export default async function ActivityPage({
  searchParams,
}: {
  searchParams: Promise<{ channel?: string; failures_only?: string }>;
}) {
  const sp = await searchParams;
  const serverApi = await getServerApi();

  let events: IngestEvent[] = [];
  let unsupported: UnsupportedSender[] = [];

  const channel = sp.channel ?? undefined;
  const failuresOnly = sp.failures_only === "true";

  try {
    // One fetch, not two — a filtered view used to fetch the full 200-row
    // feed AND a separately-filtered 200-row feed on every load. The stats
    // strip below reflects whatever's actually fetched: the global top-200
    // with no filter active, or the current filtered view when one is —
    // consistent with what's visible in the table either way.
    [events, unsupported] = await Promise.all([
      serverApi.ingest.activity({ channel, failures_only: failuresOnly, limit: 200 }),
      serverApi.ingest.unsupported(),
    ]);
  } catch {
    /* API offline */
  }

  const smsCt   = events.filter(e => e.channel === "sms").length;
  const emailCt = events.filter(e => e.channel === "email").length;
  const failCt  = events.filter(e => ["skipped", "unresolved_account", "error"].includes(e.status)).length;

  return (
    <div className="max-w-4xl space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="font-display text-xl font-semibold tracking-tight flex items-center gap-2">
            <Activity className="h-5 w-5" /> Ingest Activity
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Every SMS and email the system has read — parsed, failed, and skipped. Expand a failure row to see the raw message.
          </p>
        </div>
        <ReconcileButton label="Retry failed" />
      </div>

      {/* Stats strip */}
      <div className="grid grid-cols-3 gap-3">
        {[
          { label: "Total", value: events.length, icon: <Activity className="h-4 w-4 text-muted-foreground" /> },
          { label: "SMS", value: smsCt, icon: <MessageSquare className="h-4 w-4 text-blue-500" /> },
          { label: "Email", value: emailCt, icon: <Mail className="h-4 w-4 text-purple-500" /> },
        ].map(({ label, value, icon }) => (
          <Card key={label} className="py-3">
            <CardContent className="flex items-center gap-3 py-0">
              {icon}
              <div>
                <p className="text-2xl font-bold tabular-nums">{value}</p>
                <p className="text-xs text-muted-foreground">{label}</p>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <UnsupportedCard items={unsupported} />

      {/* Activity feed */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <Activity className="h-4 w-4" />
            Activity feed
            <span className="ml-auto text-xs font-normal text-muted-foreground">
              {failCt > 0 && <span className="text-destructive mr-2">{failCt} failure{failCt > 1 ? "s" : ""}</span>}
              {events.length} shown
            </span>
          </CardTitle>
          {/* Filter links */}
          <div className="flex gap-1.5 flex-wrap mt-1">
            {[
              { label: "All",    href: "/activity" },
              { label: "SMS",    href: "/activity?channel=sms" },
              { label: "Email",  href: "/activity?channel=email" },
              { label: "Failures", href: "/activity?failures_only=true" },
            ].map(({ label, href }) => {
              const isActive =
                label === "All"      ? !channel && !failuresOnly :
                label === "SMS"      ? channel === "sms" :
                label === "Email"    ? channel === "email" :
                label === "Failures" ? failuresOnly : false;
              return (
                <Link
                  key={label}
                  href={href}
                  scroll={false}
                  className={`px-2.5 py-1 rounded-full text-xs font-medium transition-colors ${
                    isActive
                      ? "bg-primary text-primary-foreground"
                      : "bg-muted text-muted-foreground hover:bg-accent"
                  }`}
                >
                  {label}
                </Link>
              );
            })}
          </div>
        </CardHeader>
        <CardContent>
          {events.length === 0 ? (
            <p className="text-sm text-muted-foreground py-4 text-center">
              No activity yet — send an SMS or trigger an email sync.
            </p>
          ) : (
            <>
            <ScrollHint />
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead>
                  <tr className="text-[10px] uppercase tracking-wider text-muted-foreground border-b">
                    <th className="pb-1.5 pr-3 font-medium">Received</th>
                    <th className="pb-1.5 pr-3 font-medium">Channel</th>
                    <th className="pb-1.5 pr-3 font-medium">Sender</th>
                    <th className="pb-1.5 pr-3 font-medium">Detail</th>
                    <th className="pb-1.5 font-medium">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((e) => <ActivityRow key={e.id} event={e} />)}
                </tbody>
              </table>
            </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
