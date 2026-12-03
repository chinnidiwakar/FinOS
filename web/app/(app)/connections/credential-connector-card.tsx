"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, RefreshCw, Trash2, ChevronDown, ChevronUp, XCircle, Clock } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ConnectorCardHeader } from "@/components/connection-status-badge";
import { api, type GrowwStatus, type MFCentralStatus, type ZerodhaStatus } from "@/lib/api";

// ── Groww ─────────────────────────────────────────────────────────────────────

interface GrowwCardProps {
  initial: GrowwStatus;
}

export function GrowwConnectorCard({ initial }: GrowwCardProps) {
  const router = useRouter();
  const [status, setStatus] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [token, setToken] = useState("");
  const [secret, setSecret] = useState("");

  async function save() {
    if (!token.trim() || !secret.trim()) return;
    setBusy("save"); setErr(null); setMsg(null);
    try {
      const s = await api.connectors.growwSave({ totp_token: token.trim(), totp_secret: secret.trim() });
      setStatus(s);
      setShowForm(false);
      setToken(""); setSecret("");
      setMsg("Connected.");
    } catch {
      setErr("Failed to save credentials.");
    } finally {
      setBusy(null);
    }
  }

  async function syncNow() {
    setBusy("sync"); setErr(null); setMsg(null);
    try {
      const r = await api.connectors.growwSync();
      setMsg(`Synced ${r.created + r.updated} holdings as of ${r.as_of}.`);
      router.refresh();
    } catch {
      setErr("Sync failed. Check your credentials.");
    } finally {
      setBusy(null);
    }
  }

  async function disconnect() {
    if (!confirm("Remove Groww credentials?")) return;
    setBusy("del"); setErr(null); setMsg(null);
    try {
      await api.connectors.growwDisconnect();
      setStatus({ configured: false, last_synced_at: null, holdings_count: 0 });
    } catch {
      setErr("Failed to disconnect.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>
          <ConnectorCardHeader
            icon={<span>📈</span>}
            title="Groww"
            status={status.configured ? "connected" : "not-connected"}
          />
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-muted-foreground">
          Syncs your Groww equity and ETF holdings daily after market close.
        </p>

        {err && (
          <div className="flex items-start gap-1.5 text-xs text-destructive bg-destructive/10 rounded px-2 py-1.5">
            <XCircle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            {err}
          </div>
        )}
        {msg && (
          <div className="flex items-center gap-1.5 text-xs text-green-700 bg-green-50 dark:bg-green-950/30 rounded px-2 py-1.5">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            {msg}
          </div>
        )}

        {status.configured ? (
          <div className="space-y-3">
            <div className="text-xs text-muted-foreground space-y-0.5">
              <div>{status.holdings_count} holdings tracked</div>
              {status.last_synced_at ? (
                <div className="flex items-center gap-1"><Clock className="h-3 w-3" /> Last synced: {status.last_synced_at}</div>
              ) : (
                <div className="text-amber-600">Not yet synced — click Sync now</div>
              )}
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <Button size="sm" variant="outline" className="h-7 text-xs" disabled={busy === "sync"} onClick={syncNow}>
                <RefreshCw className="h-3.5 w-3.5 mr-1" />
                {busy === "sync" ? "Syncing…" : "Sync now"}
              </Button>
              <Button
                size="sm" variant="ghost"
                className="h-7 text-xs"
                onClick={() => setShowForm((v) => !v)}
              >
                {showForm ? <ChevronUp className="h-3.5 w-3.5 mr-1" /> : <ChevronDown className="h-3.5 w-3.5 mr-1" />}
                Edit credentials
              </Button>
              <Button
                size="sm" variant="ghost"
                className="h-7 text-xs text-destructive hover:text-destructive ml-auto"
                disabled={busy === "del"}
                onClick={disconnect}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="text-xs text-muted-foreground space-y-1">
              <p className="font-medium text-foreground">How to set up:</p>
              <ol className="list-decimal list-inside space-y-0.5 pl-1">
                <li>Go to <span className="font-mono">groww.in/trade-api</span> and register for API access</li>
                <li>From the API dashboard, generate a TOTP token and scan the QR code to get the secret</li>
                <li>Paste both below</li>
              </ol>
            </div>
          </div>
        )}

        {(showForm || !status.configured) && (
          <div className="space-y-2 pt-1">
            <div className="space-y-1">
              <label className="text-xs font-medium">TOTP Token</label>
              <input
                type="password"
                placeholder="eyJraWQi…"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-xs font-mono"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">TOTP Secret (QR code seed)</label>
              <input
                type="password"
                placeholder="D2ZPBVDT…"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-xs font-mono"
              />
            </div>
            <Button size="sm" className="h-7 text-xs" disabled={busy === "save" || !token || !secret} onClick={save}>
              <CheckCircle2 className="h-3.5 w-3.5 mr-1" />
              {busy === "save" ? "Saving…" : "Connect"}
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ── MFCentral ─────────────────────────────────────────────────────────────────
//
// 2026-08-07: added because the mobile app's MFCentral card told users to
// "visit the web app to connect/disconnect accounts" but no such UI existed
// here — PAN + security answer could only be set via a raw API call. The
// actual login *session* (Bearer token) can still only be established via
// the mobile app's WebView (MFCentralConnectScreen) — no browser-based login
// exists for MFCentral on web — so this card manages credentials + shows
// live status, and can trigger a sync using whatever token is already on
// file, but can't itself (re)establish that token.

interface MFCentralCardProps {
  initial: MFCentralStatus;
}

export function MFCentralConnectorCard({ initial }: MFCentralCardProps) {
  const router = useRouter();
  const [status, setStatus] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [pan, setPan] = useState("");
  const [securityAnswer, setSecurityAnswer] = useState("");

  async function save() {
    if (!pan.trim() || !securityAnswer.trim()) return;
    setBusy("save"); setErr(null); setMsg(null);
    try {
      const s = await api.connectors.mfcentralSave({ pan: pan.trim().toUpperCase(), security_answer: securityAnswer });
      setStatus(s);
      setShowForm(false);
      setPan(""); setSecurityAnswer("");
      setMsg(
        s.token_connected
          ? "Saved."
          : "Saved. Establish the session via the mobile app (Connections → MFCentral → Connect / Refresh) before syncing."
      );
    } catch {
      setErr("Failed to save credentials.");
    } finally {
      setBusy(null);
    }
  }

  async function syncNow() {
    setBusy("sync"); setErr(null); setMsg(null);
    try {
      const r = await api.connectors.mfcentralSync();
      setMsg(`Synced ${r.created + r.updated} holdings as of ${r.as_of}.`);
      router.refresh();
    } catch {
      setErr("Sync failed — the session may have expired. Reconnect via the mobile app.");
    } finally {
      setBusy(null);
    }
  }

  async function disconnect() {
    if (!confirm("Remove MFCentral credentials and session?")) return;
    setBusy("del"); setErr(null); setMsg(null);
    try {
      await api.connectors.mfcentralDisconnect();
      setStatus({ configured: false, pan_masked: null, last_synced_at: null, holdings_count: 0, token_connected: false });
    } catch {
      setErr("Failed to disconnect.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>
          <ConnectorCardHeader
            icon={<span>📊</span>}
            title="MFCentral Mutual Funds"
            status={status.token_connected ? "connected" : status.configured ? "needs-reconnect" : "not-connected"}
            statusLabel={status.token_connected || !status.configured ? undefined : "Needs mobile reconnect"}
          />
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-muted-foreground">
          Syncs mutual fund holdings nightly. PAN + security answer are set here; the login
          session itself (expires roughly every 24h, no automatic fallback) can only be
          established via the mobile app — Connections → MFCentral → Connect / Refresh.
        </p>

        {err && (
          <div className="flex items-start gap-1.5 text-xs text-destructive bg-destructive/10 rounded px-2 py-1.5">
            <XCircle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            {err}
          </div>
        )}
        {msg && (
          <div className="flex items-center gap-1.5 text-xs text-green-700 bg-green-50 dark:bg-green-950/30 rounded px-2 py-1.5">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            {msg}
          </div>
        )}

        {status.configured ? (
          <div className="space-y-3">
            <div className="text-xs text-muted-foreground space-y-0.5">
              <div>PAN: <span className="font-mono">{status.pan_masked}</span></div>
              <div>{status.holdings_count} fund holdings tracked</div>
              {status.last_synced_at ? (
                <div className="flex items-center gap-1"><Clock className="h-3 w-3" /> Last synced: {status.last_synced_at}</div>
              ) : (
                <div className="text-amber-600">Not yet synced</div>
              )}
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <Button
                size="sm" variant="outline" className="h-7 text-xs"
                disabled={busy === "sync" || !status.token_connected}
                onClick={syncNow}
              >
                <RefreshCw className="h-3.5 w-3.5 mr-1" />
                {busy === "sync" ? "Syncing…" : "Sync now"}
              </Button>
              <Button
                size="sm" variant="ghost"
                className="h-7 text-xs"
                onClick={() => setShowForm((v) => !v)}
              >
                {showForm ? <ChevronUp className="h-3.5 w-3.5 mr-1" /> : <ChevronDown className="h-3.5 w-3.5 mr-1" />}
                Edit credentials
              </Button>
              <Button
                size="sm" variant="ghost"
                className="h-7 text-xs text-destructive hover:text-destructive ml-auto"
                disabled={busy === "del"}
                onClick={disconnect}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="text-xs text-muted-foreground space-y-1">
              <p className="font-medium text-foreground">How to set up:</p>
              <ol className="list-decimal list-inside space-y-0.5 pl-1">
                <li>Enter your PAN and MFCentral security question answer below</li>
                <li>Then open the mobile app → Connections → MFCentral → Connect / Refresh to establish the login session</li>
              </ol>
            </div>
          </div>
        )}

        {(showForm || !status.configured) && (
          <div className="space-y-2 pt-1">
            <div className="space-y-1">
              <label className="text-xs font-medium">PAN</label>
              <input
                type="text"
                placeholder="ABCDE1234F"
                value={pan}
                onChange={(e) => setPan(e.target.value.toUpperCase())}
                maxLength={10}
                className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-xs font-mono uppercase"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium">Security Question Answer</label>
              <input
                type="password"
                placeholder="Your MFCentral security answer"
                value={securityAnswer}
                onChange={(e) => setSecurityAnswer(e.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-xs"
              />
            </div>
            <Button size="sm" className="h-7 text-xs" disabled={busy === "save" || !pan || !securityAnswer} onClick={save}>
              <CheckCircle2 className="h-3.5 w-3.5 mr-1" />
              {busy === "save" ? "Saving…" : "Save"}
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ── Zerodha (Kite Connect) ────────────────────────────────────────────────────

interface ZerodhaCardProps {
  initial: ZerodhaStatus;
}

export function ZerodhaConnectorCard({ initial }: ZerodhaCardProps) {
  const router = useRouter();
  const [status, setStatus] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");

  async function save() {
    if (!apiKey.trim() || !apiSecret.trim()) return;
    setBusy("save"); setErr(null); setMsg(null);
    try {
      const s = await api.connectors.zerodhaSave({ api_key: apiKey.trim(), api_secret: apiSecret.trim() });
      setStatus(s);
      setShowForm(false);
      setApiKey(""); setApiSecret("");
      setMsg("API credentials saved. Click Connect with Kite to log in.");
    } catch {
      setErr("Failed to save Zerodha API credentials.");
    } finally {
      setBusy(null);
    }
  }

  async function connectKite() {
    setBusy("connect"); setErr(null); setMsg(null);
    try {
      const { url } = await api.connectors.zerodhaLoginUrl();
      window.location.href = url;
    } catch {
      setErr("Could not start Kite login. Check your API key.");
      setBusy(null);
    }
  }

  async function syncNow() {
    setBusy("sync"); setErr(null); setMsg(null);
    try {
      const r = await api.connectors.zerodhaSync();
      setMsg(`Synced ${r.stocks_count} stocks/ETFs and ${r.mf_count} mutual funds as of ${r.as_of}.`);
      router.refresh();
    } catch (e) {
      const message = e instanceof Error ? e.message : "";
      if (message.includes("401") || message.toLowerCase().includes("expired")) {
        setStatus(s => ({ ...s, token_connected: false }));
        setErr("Daily Kite session expired — click Reconnect with Kite to sync latest prices.");
      } else {
        setErr("Sync failed. Please reconnect with Kite and try again.");
      }
    } finally {
      setBusy(null);
    }
  }

  async function disconnect() {
    if (!confirm("Remove Zerodha API credentials?")) return;
    setBusy("del"); setErr(null); setMsg(null);
    try {
      await api.connectors.zerodhaDisconnect();
      setStatus({ configured: false, token_connected: false, last_synced_at: null, holdings_count: 0 });
    } catch {
      setErr("Failed to disconnect.");
    } finally {
      setBusy(null);
    }
  }

  const badgeStatus = !status.configured
    ? "not-connected"
    : status.token_connected
      ? "connected"
      : "needs-reconnect";

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>
          <ConnectorCardHeader
            icon={<span>🪁</span>}
            title="Zerodha (Kite)"
            status={badgeStatus}
          />
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-muted-foreground">
          Syncs your Zerodha equity/ETF holdings and Coin mutual funds using your Kite Connect API app.
        </p>

        {status.configured && !status.token_connected && (
          <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-50/70 dark:bg-amber-950/30 px-2.5 py-2 text-xs text-amber-800 dark:text-amber-300">
            <Clock className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            <span>Kite Connect sessions expire daily at 06:00 IST. Reconnect to sync your latest stock &amp; mutual fund values.</span>
          </div>
        )}

        {err && (
          <div className="flex items-start gap-1.5 text-xs text-destructive bg-destructive/10 rounded px-2 py-1.5">
            <XCircle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            {err}
          </div>
        )}
        {msg && (
          <div className="flex items-center gap-1.5 text-xs text-green-700 bg-green-50 dark:bg-green-950/30 rounded px-2 py-1.5">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            {msg}
          </div>
        )}

        {status.configured ? (
          <div className="space-y-3">
            <div className="text-xs text-muted-foreground space-y-0.5">
              <div>Holdings tracked: <span className="font-medium text-foreground">{status.holdings_count}</span></div>
              {status.last_synced_at && (
                <div>Last synced: <span className="font-medium text-foreground">{status.last_synced_at}</span></div>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant={status.token_connected ? "outline" : "default"} onClick={connectKite} disabled={busy !== null}>
                {busy === "connect" ? "Redirecting…" : status.token_connected ? "Reconnect with Kite" : "Connect with Kite"}
              </Button>
              {status.token_connected && (
                <Button size="sm" variant="outline" onClick={syncNow} disabled={busy !== null}>
                  <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${busy === "sync" ? "animate-spin" : ""}`} />
                  {busy === "sync" ? "Syncing…" : "Sync now"}
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => setShowForm(f => !f)} disabled={busy !== null}>
                Update API key
              </Button>
              <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive" onClick={disconnect} disabled={busy !== null}>
                <Trash2 className="h-3.5 w-3.5 mr-1" /> Disconnect
              </Button>
            </div>
          </div>
        ) : (
          <Button size="sm" onClick={() => setShowForm(f => !f)}>
            {showForm ? "Cancel" : "Configure Zerodha"}
          </Button>
        )}

        {showForm && (
          <div className="border rounded-md p-3 space-y-2.5 bg-muted/30">
            <div className="text-xs text-muted-foreground space-y-1">
              <p className="font-medium text-foreground">How to set up Zerodha (Kite Connect):</p>
              <ol className="list-decimal list-inside space-y-0.5">
                <li>Create a free Personal app at <span className="font-mono">developers.kite.trade</span>.</li>
                <li>
                  Set the app&apos;s <strong>Redirect URL</strong> to:{" "}
                  <code className="bg-background px-1 py-0.5 rounded border text-[11px] break-all">
                    {typeof window !== "undefined" ? `${window.location.origin}/api/v1/connectors/zerodha/callback` : "/api/v1/connectors/zerodha/callback"}
                  </code>
                </li>
                <li>Paste your API Key &amp; API Secret below, save, then click <strong>Connect with Kite</strong>.</li>
              </ol>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium">API Key</label>
              <input
                type="text"
                value={apiKey}
                onChange={e => setApiKey(e.target.value)}
                placeholder="Paste Kite API key"
                className="w-full rounded border bg-background px-2.5 py-1.5 text-xs font-mono"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium">API Secret</label>
              <input
                type="password"
                value={apiSecret}
                onChange={e => setApiSecret(e.target.value)}
                placeholder="Paste Kite API secret"
                className="w-full rounded border bg-background px-2.5 py-1.5 text-xs font-mono"
              />
            </div>
            <div className="flex gap-2">
              <Button size="sm" onClick={save} disabled={busy === "save" || !apiKey.trim() || !apiSecret.trim()}>
                {busy === "save" ? "Saving…" : "Save"}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setShowForm(false)}>Cancel</Button>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
