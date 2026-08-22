"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Plug, ExternalLink, RefreshCw, Trash2, RotateCcw } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { ConnectionStatusBadge, ConnectorCardHeader, type ConnectionStatus } from "@/components/connection-status-badge";
import { api, type Connection, type ProviderCard } from "@/lib/api";

const STATUS: Record<string, { label: string; status: ConnectionStatus }> = {
  active:  { label: "Connected", status: "connected" },
  error:   { label: "Needs reconnect", status: "needs-reconnect" },
  revoked: { label: "Revoked", status: "not-connected" },
};

function fmtTs(ts: string | null) {
  if (!ts) return "never";
  try {
    return new Date(ts).toLocaleString("en-IN", {
      day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false,
      timeZone: "Asia/Kolkata",
    });
  } catch {
    return ts;
  }
}

export function ConnectionCard({ provider }: { provider: ProviderCard }) {
  const router = useRouter();
  const [conns, setConns] = useState<Connection[]>(provider.connections);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // useState's initial value only applies on mount — router.refresh() after a
  // successful syncNow() re-fetches `provider` server-side with a fresh
  // last_synced_at, but without this the local `conns` state never re-syncs
  // to it, so the card silently keeps showing the pre-sync timestamp forever.
  useEffect(() => {
    setConns(provider.connections);
  }, [provider.connections]);

  async function connect() {
    setBusy("connect");
    setErr(null);
    try {
      const { auth_url } = await api.connections.authorize(provider.key);
      window.location.href = auth_url;
    } catch {
      setErr("Could not start the connection.");
      setBusy(null);
    }
  }

  async function toggle(c: Connection) {
    setBusy(c.id);
    setErr(null);
    try {
      const updated = await api.connections.setAutoSync(c.id, !c.auto_sync);
      setConns((cs) => cs.map((x) => (x.id === updated.id ? updated : x)));
    } catch {
      setErr("Failed to update auto-sync.");
    } finally {
      setBusy(null);
    }
  }

  async function syncNow(c: Connection) {
    setBusy(c.id);
    setErr(null);
    try {
      await api.connections.syncNow(c.id);
      router.refresh();
    } catch {
      // Flip to error locally so the Reconnect button appears immediately
      setConns((cs) => cs.map((x) => x.id === c.id ? { ...x, status: "error" } : x));
      setErr("Sync failed — reconnect to fix this.");
    } finally {
      setBusy(null);
    }
  }

  async function reconnect() {
    setBusy("connect");
    setErr(null);
    try {
      const { auth_url } = await api.connections.authorize(provider.key);
      window.location.href = auth_url;
    } catch {
      setErr("Could not start reconnection.");
      setBusy(null);
    }
  }

  async function disconnect(c: Connection) {
    if (!confirm(`Disconnect ${c.external_account ?? provider.display_name}?`)) return;
    setBusy(c.id);
    setErr(null);
    try {
      await api.connections.disconnect(c.id);
      setConns((cs) => cs.filter((x) => x.id !== c.id));
    } catch {
      setErr("Failed to disconnect.");
    } finally {
      setBusy(null);
    }
  }

  const connected = conns.length > 0;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>
          <ConnectorCardHeader
            icon={<Plug className="h-4 w-4" />}
            title={provider.display_name}
            status={connected ? "connected" : "not-connected"}
          />
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground">{provider.description}</p>
        {err && <p className="text-xs text-destructive">{err}</p>}

        {!provider.configured ? (
          <p className="text-xs text-muted-foreground">
            Not configured on the server (OAuth client credentials missing).
          </p>
        ) : (
          <>
            {conns.length > 0 && (
              <div className="divide-y rounded-md border">
                {conns.map((c) => {
                  const st = STATUS[c.status] ?? { label: c.status, status: "not-connected" as const };
                  return (
                    <div key={c.id} className="p-3 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium truncate">
                          {c.external_account ?? "Connected account"}
                        </span>
                        <ConnectionStatusBadge status={st.status} label={st.label} className="shrink-0" />
                      </div>
                      {c.status === "error" && c.last_error && (
                        <p className="text-xs text-destructive truncate">{c.last_error}</p>
                      )}
                      <div className="flex items-center gap-3 flex-wrap">
                        {c.status !== "error" && (
                          <>
                            <label className="flex items-center gap-2 text-sm">
                              <input
                                type="checkbox"
                                checked={c.auto_sync}
                                disabled={busy === c.id}
                                onChange={() => toggle(c)}
                                className="rounded border-input"
                              />
                              Auto-sync
                            </label>
                            <Separator orientation="vertical" className="h-5" />
                            <span className="text-xs text-muted-foreground">
                              Last sync: {fmtTs(c.last_synced_at)}
                            </span>
                          </>
                        )}
                        <div className={`flex items-center gap-1.5 ${c.status !== "error" ? "ml-auto" : ""}`}>
                          {c.status === "error" ? (
                            <Button
                              variant="default"
                              size="sm"
                              className="h-7 text-xs"
                              disabled={busy === "connect"}
                              onClick={reconnect}
                            >
                              <RotateCcw className="h-3.5 w-3.5 mr-1" />
                              {busy === "connect" ? "Redirecting…" : "Reconnect"}
                            </Button>
                          ) : (
                            <Button
                              variant="outline"
                              size="sm"
                              className="h-7 text-xs"
                              disabled={busy === c.id}
                              onClick={() => syncNow(c)}
                            >
                              <RefreshCw className="h-3.5 w-3.5 mr-1" />
                              {busy === c.id ? "…" : "Sync now"}
                            </Button>
                          )}
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 text-xs text-destructive hover:text-destructive"
                            disabled={busy === c.id || busy === "connect"}
                            onClick={() => disconnect(c)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <Button size="sm" disabled={busy === "connect"} onClick={connect}>
              <ExternalLink className="h-3.5 w-3.5 mr-1.5" />
              {busy === "connect" ? "Connecting…" : connected ? "Connect another account" : "Connect"}
            </Button>
          </>
        )}
      </CardContent>
    </Card>
  );
}
