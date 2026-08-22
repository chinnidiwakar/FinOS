"use client";

import { useState } from "react";
import { CheckCircle2, Copy, Check, Eye, EyeOff, Bot, RefreshCw } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

interface Props {
  initialToken: string;
  apiBaseUrl: string; // e.g. "https://finos.arunsharma.me/api"
}

export function McpAccessCard({ initialToken, apiBaseUrl }: Props) {
  const [token, setToken]       = useState(initialToken);
  const [reveal, setReveal]     = useState(false);
  const [copied, setCopied]     = useState(false);
  const [rotating, setRotating] = useState(false);
  const [error, setError]       = useState<string | null>(null);

  const masked = token ? `${token.slice(0, 4)}${"•".repeat(Math.max(token.length - 8, 4))}${token.slice(-4)}` : "";

  const config = `{
  "mcpServers": {
    "finos": {
      "command": "/path/to/finos/api/mcp/.venv/bin/python",
      "args": ["/path/to/finos/api/mcp/server.py"],
      "env": {
        "FINOS_MCP_TOKEN": "${reveal ? token : masked}",
        "FINOS_API_BASE_URL": "${apiBaseUrl}"
      }
    }
  }
}`;

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(token);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* clipboard unavailable */ }
  }

  async function rotate() {
    if (!confirm("Regenerate the MCP key? Any agent config using the old key will stop working until you update it.")) return;
    setError(null);
    setRotating(true);
    try {
      const res = await fetch("/api/v1/mcp/token/rotate", { method: "POST" });
      if (!res.ok) throw new Error(String(res.status));
      const data = await res.json();
      setToken(data.token);
      setReveal(true);
    } catch {
      setError("Could not regenerate the key. Try again.");
    } finally {
      setRotating(false);
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Bot className="h-4 w-4" />
          MCP Access
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-center gap-2 text-sm">
          <CheckCircle2 className="h-4 w-4 text-green-600" />
          <span className="text-green-700 font-medium">Your personal key is ready</span>
        </div>
        <p className="text-xs text-muted-foreground">
          Lets an MCP client (Claude Code, Claude Desktop) read your FinOS data —
          net worth, transactions, spend, bills, investments — read-only. Every
          call is recorded server-side in the audit log.
        </p>

        <div className="space-y-2">
          <div>
            <p className="text-muted-foreground text-xs mb-1">Bearer token</p>
            <div className="flex items-center gap-2">
              <code className="flex-1 rounded-md bg-muted px-3 py-2 text-xs font-mono break-all">
                {reveal ? token : masked}
              </code>
              <Button type="button" variant="outline" size="icon" className="h-8 w-8 shrink-0"
                onClick={() => setReveal(v => !v)} title={reveal ? "Hide" : "Reveal"}>
                {reveal ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </Button>
              <Button type="button" variant="outline" size="icon" className="h-8 w-8 shrink-0"
                onClick={copyToken} title="Copy">
                {copied ? <Check className="h-3.5 w-3.5 text-green-600" /> : <Copy className="h-3.5 w-3.5" />}
              </Button>
            </div>
          </div>

          <div>
            <p className="text-muted-foreground text-xs mb-1">.mcp.json (paths relative to your finos checkout)</p>
            <pre className="rounded-md bg-muted px-3 py-2 text-[11px] font-mono overflow-x-auto whitespace-pre">{config}</pre>
          </div>

          <div className="flex items-center justify-between pt-1">
            <Button type="button" variant="ghost" size="sm" className="text-xs text-muted-foreground gap-1.5"
              onClick={rotate} disabled={rotating}>
              <RefreshCw className={`h-3.5 w-3.5 ${rotating ? "animate-spin" : ""}`} />
              {rotating ? "Regenerating…" : "Regenerate key"}
            </Button>
            {error && <span className="text-xs text-destructive">{error}</span>}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
