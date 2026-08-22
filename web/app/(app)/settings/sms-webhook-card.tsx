"use client";

import { useState } from "react";
import { CheckCircle2, Copy, Check, Eye, EyeOff, MessageSquare, ExternalLink, RefreshCw } from "lucide-react";
import Link from "next/link";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

interface Props {
  initialToken: string;
  endpoint: string; // e.g. "https://finos.arunsharma.me/api/v1/ingest/sms"
}

export function SmsWebhookCard({ initialToken, endpoint }: Props) {
  const [token, setToken]       = useState(initialToken);
  const [reveal, setReveal]     = useState(false);
  const [copied, setCopied]     = useState(false);
  const [rotating, setRotating] = useState(false);
  const [error, setError]       = useState<string | null>(null);

  const masked = token ? `${token.slice(0, 4)}${"•".repeat(Math.max(token.length - 8, 4))}${token.slice(-4)}` : "";

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(token);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* clipboard unavailable */ }
  }

  async function rotate() {
    if (!confirm("Regenerate the SMS key? Your phone will stop sending until you update it with the new key.")) return;
    setError(null);
    setRotating(true);
    try {
      const res = await fetch("/api/v1/ingest/sms/token/rotate", { method: "POST" });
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
          <MessageSquare className="h-4 w-4" />
          SMS Webhook
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-center gap-2 text-sm">
          <CheckCircle2 className="h-4 w-4 text-green-600" />
          <span className="text-green-700 font-medium">Your personal key is ready</span>
        </div>

        <div className="space-y-2">
          <div className="rounded-md bg-muted px-3 py-2 text-xs font-mono text-muted-foreground break-all">
            POST {endpoint}
          </div>

          <div>
            <p className="text-muted-foreground text-xs mb-1">X-API-Key (maps each SMS to your account)</p>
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

          <div className="flex items-center justify-between pt-1">
            <Button type="button" variant="ghost" size="sm" className="text-xs text-muted-foreground gap-1.5"
              onClick={rotate} disabled={rotating}>
              <RefreshCw className={`h-3.5 w-3.5 ${rotating ? "animate-spin" : ""}`} />
              {rotating ? "Regenerating…" : "Regenerate key"}
            </Button>
            {error && <span className="text-xs text-destructive">{error}</span>}
          </div>
        </div>

        <Link href="/activity?channel=sms" className="inline-flex items-center gap-1.5 text-sm text-primary hover:underline">
          <ExternalLink className="h-3.5 w-3.5" />
          View SMS activity log
        </Link>
      </CardContent>
    </Card>
  );
}
