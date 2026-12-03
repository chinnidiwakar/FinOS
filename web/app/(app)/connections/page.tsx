import { Plug, CheckCircle2, AlertCircle, Mail, ExternalLink } from "lucide-react";
import Link from "next/link";
import { getServerApi } from "@/lib/api/server";
import type { ConnectionsResponse } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConnectionCard } from "./connection-card";
import { GrowwConnectorCard, MFCentralConnectorCard, ZerodhaConnectorCard } from "./credential-connector-card";

export const dynamic = "force-dynamic";


const ERROR_MESSAGES: Record<string, string> = {
  missing_code: "Authorization was cancelled.",
  expired_state: "The connection request expired — please try again.",
  token_exchange_failed: "Could not complete authorization with the provider.",
  no_refresh_token: "No refresh token returned — remove FinOS from your Google account permissions and try again.",
  gmail_permission_required: "You must allow the Gmail access permission (the 'Read, compose, send…' checkbox) on the consent screen for email sync to work.",
  unknown_provider: "Unknown provider.",
  access_denied: "Access was denied.",
};

export default async function ConnectionsPage({
  searchParams,
}: {
  searchParams: Promise<{ connected?: string; error?: string }>;
}) {
  const sp = await searchParams;
  const serverApi = await getServerApi();

  let data: ConnectionsResponse = { providers: [] };
  try {
    data = await serverApi.connections.list();
  } catch {
    /* API offline */
  }

  const hasGoogle = data.providers.some((p) => p.key === "google" && p.connections.some((c) => c.status === "active"));

  // Fetch credential connector statuses (non-fatal if API offline)
  const [growwStatus, mfcentralStatus, zerodhaStatus] = await Promise.all([
    serverApi.connectors.growwStatus()
      .catch(() => ({ configured: false, last_synced_at: null, holdings_count: 0 })),
    serverApi.connectors.mfcentralStatus()
      .catch(() => ({ configured: false, pan_masked: null, last_synced_at: null, holdings_count: 0, token_connected: false })),
    serverApi.connectors.zerodhaStatus()
      .catch(() => ({ configured: false, token_connected: false, last_synced_at: null, holdings_count: 0 })),
  ]);

  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="font-display text-xl font-semibold tracking-tight flex items-center gap-2">
          <Plug className="h-5 w-5" /> Connections
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          Connect services to auto-sync data into your finance system. Each
          connection is private to your profile.
        </p>
      </div>

      {sp.connected && (
        <div className="flex items-center gap-2 rounded-md border border-green-600/30 bg-green-600/10 px-3 py-2 text-sm text-green-700">
          <CheckCircle2 className="h-4 w-4" /> Connected successfully.
        </div>
      )}
      {sp.error && (
        <div className="flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4" />
          {ERROR_MESSAGES[sp.error] ?? "Something went wrong connecting the service."}
        </div>
      )}

      {/* OAuth-based connectors (Gmail) */}
      {data.providers.map((p) => (
        <ConnectionCard key={p.key} provider={p} />
      ))}

      {/* Credential-based connectors */}
      <ZerodhaConnectorCard initial={zerodhaStatus} />
      <GrowwConnectorCard initial={growwStatus} />
      <MFCentralConnectorCard initial={mfcentralStatus} />

      {hasGoogle && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Mail className="h-4 w-4" />
              Email activity
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-xs text-muted-foreground mb-3">
              See every email the poller has read — parsed, skipped, and failed — with raw message access for building missing parsers.
            </p>
            <Link href="/activity?channel=email" className="inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
              <ExternalLink className="h-3.5 w-3.5" />
              View email activity log
            </Link>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
