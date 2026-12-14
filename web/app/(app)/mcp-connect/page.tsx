"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";

function ConnectContent() {
  const requestId = useSearchParams().get("request_id");
  const [state, setState] = useState<"loading" | "ready" | "deciding" | "error">("loading");
  const [clientName, setClientName] = useState<string>("An MCP client");
  const [scopes, setScopes] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!requestId) {
      setError("Missing connection request. Ask claude.ai to reconnect.");
      setState("error");
      return;
    }
    api.mcp
      .pendingAuthorization(requestId)
      .then(({ client_name, scopes }) => {
        setClientName(client_name);
        setScopes(scopes);
        setState("ready");
      })
      .catch(() => {
        setError("This connection request has expired. Ask claude.ai to reconnect.");
        setState("error");
      });
  }, [requestId]);

  async function decide(action: "approve" | "deny") {
    if (!requestId) return;
    setState("deciding");
    try {
      const { redirect_uri } =
        action === "approve"
          ? await api.mcp.approveAuthorization(requestId)
          : await api.mcp.denyAuthorization(requestId);
      if (!redirect_uri.startsWith("https://") && !redirect_uri.startsWith("http://")) {
        throw new Error("Invalid redirect URI scheme");
      }
      window.location.href = redirect_uri;
    } catch {
      setError("Something went wrong. Ask claude.ai to reconnect.");
      setState("error");
    }
  }

  return (
    <div className="mx-auto max-w-md py-12">
      <Card>
        <CardHeader className="items-center text-center">
          <ShieldCheck className="h-8 w-8 text-primary" />
          <CardTitle className="text-lg">Connect to FinOS</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-center">
          {state === "loading" && <p className="text-sm text-muted-foreground">Loading…</p>}
          {state === "error" && <p className="text-sm text-destructive">{error}</p>}
          {(state === "ready" || state === "deciding") && (
            <>
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-foreground">{clientName}</span> wants read-only
                access to your FinOS data:
              </p>
              <ul className="text-sm text-muted-foreground list-disc list-inside text-left mx-auto w-fit">
                {scopes.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
              <div className="flex justify-center gap-3 pt-2">
                <Button variant="outline" disabled={state === "deciding"} onClick={() => decide("deny")}>
                  Deny
                </Button>
                <Button disabled={state === "deciding"} onClick={() => decide("approve")}>
                  {state === "deciding" ? "Connecting…" : "Approve"}
                </Button>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default function McpConnectPage() {
  return (
    <Suspense>
      <ConnectContent />
    </Suspense>
  );
}
