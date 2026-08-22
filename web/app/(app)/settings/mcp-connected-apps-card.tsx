"use client";

import { useState } from "react";
import { Link2, Trash2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api, type McpOAuthGrant } from "@/lib/api";

function fmtTs(ts: string | null) {
  if (!ts) return "never";
  try {
    return new Date(ts).toLocaleString("en-IN", {
      day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false,
    });
  } catch {
    return ts;
  }
}

export function McpConnectedAppsCard({ initialGrants }: { initialGrants: McpOAuthGrant[] }) {
  const [grants, setGrants] = useState(initialGrants.filter((g) => !g.revoked_at));
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function revoke(g: McpOAuthGrant) {
    if (!confirm(`Disconnect ${g.client_name}? It will lose access to your FinOS data immediately.`)) return;
    setBusy(g.id);
    setError(null);
    try {
      await api.mcp.revokeGrant(g.id);
      setGrants((gs) => gs.filter((x) => x.id !== g.id));
    } catch {
      setError("Failed to disconnect.");
    } finally {
      setBusy(null);
    }
  }

  if (grants.length === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Link2 className="h-4 w-4" />
          Connected Apps
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-xs text-muted-foreground">
          Remote MCP connectors (e.g. claude.ai) that have been granted read-only
          access to your FinOS data via OAuth.
        </p>
        {error && <p className="text-xs text-destructive">{error}</p>}
        <div className="divide-y rounded-md border">
          {grants.map((g) => (
            <div key={g.id} className="p-3 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium truncate">{g.client_name}</span>
                  <Badge variant="default" className="text-xs shrink-0">Connected</Badge>
                </div>
                <p className="text-xs text-muted-foreground">
                  Connected {fmtTs(g.created_at)} · Last used {fmtTs(g.last_used_at)}
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 shrink-0 p-0 text-destructive hover:text-destructive"
                disabled={busy === g.id}
                onClick={() => revoke(g)}
                title="Disconnect"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
