"use client";

import { useState } from "react";
import { ListFilter, Plus, Trash2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, type SmsSenderRule } from "@/lib/api";

interface Props {
  initialRules: SmsSenderRule[];
}

/**
 * Which SMS senders Android forwards for ingestion — backend-configurable
 * instead of hardcoded in the app, so a new bank/wallet sender can be added
 * without a mobile release. The app fetches the active list periodically.
 */
export function SmsSendersCard({ initialRules }: Props) {
  const [rules, setRules] = useState(initialRules);
  const [pattern, setPattern] = useState("");
  const [provider, setProvider] = useState("");
  const [kind, setKind] = useState<"bank" | "wallet">("wallet");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function addRule(e: React.FormEvent) {
    e.preventDefault();
    if (!pattern.trim() || !provider.trim()) return;
    setError(null);
    setSaving(true);
    try {
      const rule = await api.ingest.smsSenders.create({
        sender_pattern: pattern.trim().toLowerCase(),
        provider: provider.trim(),
        kind,
      });
      setRules(r => [...r, rule]);
      setPattern("");
      setProvider("");
    } catch {
      setError("Could not add sender. It may already exist.");
    } finally {
      setSaving(false);
    }
  }

  async function toggleActive(rule: SmsSenderRule) {
    const updated = await api.ingest.smsSenders.setActive(rule.id, !rule.is_active);
    setRules(rs => rs.map(r => (r.id === rule.id ? updated : r)));
  }

  async function removeRule(rule: SmsSenderRule) {
    if (!confirm(`Stop forwarding SMS from "${rule.sender_pattern}"?`)) return;
    await api.ingest.smsSenders.delete(rule.id);
    setRules(rs => rs.filter(r => r.id !== rule.id));
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <ListFilter className="h-4 w-4" />
          SMS Senders
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-xs text-muted-foreground">
          Only SMS from these senders are forwarded to FinOS for ingestion. Add a new
          bank or wallet here — no app update needed.
        </p>

        <div className="space-y-1.5">
          {rules.length === 0 && (
            <p className="text-sm text-muted-foreground italic">No sender rules yet.</p>
          )}
          {rules.map(rule => (
            <div key={rule.id} className="flex items-center justify-between gap-2 rounded-md border px-3 py-2">
              <div className="flex min-w-0 items-center gap-2">
                <Badge variant={rule.kind === "wallet" ? "default" : "secondary"} className="shrink-0 text-xs">
                  {rule.kind}
                </Badge>
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{rule.provider}</p>
                  <p className="truncate font-mono text-xs text-muted-foreground">{rule.sender_pattern}</p>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <Button
                  type="button" variant="ghost" size="sm"
                  className="h-7 px-2 text-xs"
                  onClick={() => toggleActive(rule)}
                >
                  {rule.is_active ? "Active" : "Inactive"}
                </Button>
                <Button
                  type="button" variant="ghost" size="icon" className="h-7 w-7"
                  onClick={() => removeRule(rule)}
                >
                  <Trash2 className="h-3.5 w-3.5 text-destructive" />
                </Button>
              </div>
            </div>
          ))}
        </div>

        <form onSubmit={addRule} className="flex flex-wrap items-end gap-2 border-t pt-3">
          <div className="min-w-0 flex-1 space-y-1">
            <label className="text-xs text-muted-foreground">Sender pattern</label>
            <Input
              placeholder="e.g. pluxee"
              value={pattern}
              onChange={e => setPattern(e.target.value)}
            />
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <label className="text-xs text-muted-foreground">Provider name</label>
            <Input
              placeholder="e.g. Pluxee"
              value={provider}
              onChange={e => setProvider(e.target.value)}
            />
          </div>
          <div className="w-28 space-y-1">
            <label className="text-xs text-muted-foreground">Kind</label>
            <Select value={kind} onValueChange={v => setKind(v as "bank" | "wallet")}>
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="bank">Bank</SelectItem>
                <SelectItem value="wallet">Wallet</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <Button type="submit" size="sm" disabled={saving} className="gap-1.5">
            <Plus className="h-3.5 w-3.5" />
            Add
          </Button>
        </form>
        {error && <p className="text-xs text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}
