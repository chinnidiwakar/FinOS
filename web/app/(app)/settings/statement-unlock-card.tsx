"use client";

import { useState } from "react";
import { Lock, Eye, EyeOff, Check, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";

interface HoldingInfo {
  id: string;
  nickname: string;
  institution: string | null;
  overrideStatus: { name_on_card_set: boolean; password_set: boolean };
}

interface Props {
  dobSet: boolean;
  statementHoldings: HoldingInfo[];
}

function Flag({ on, label }: { on: boolean; label: string }) {
  return (
    <span className={`inline-flex items-center gap-1 text-xs ${on ? "text-green-600" : "text-muted-foreground"}`}>
      {on ? <Check className="h-3 w-3" /> : <X className="h-3 w-3" />}
      {label}
    </span>
  );
}

function DobSection({ initialSet }: { initialSet: boolean }) {
  const [dob, setDob]       = useState("");
  const [isSet, setIsSet]   = useState(initialSet);
  const [loading, setLoading] = useState(false);
  const [msg, setMsg]       = useState<{ ok: boolean; text: string } | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true); setMsg(null);
    try {
      await api.statementSecrets.setDob(dob);
      setIsSet(true);
      setDob("");
      setMsg({ ok: true, text: "Saved." });
    } catch {
      setMsg({ ok: false, text: "Failed to save." });
    } finally {
      setLoading(false);
    }
  }

  async function clear() {
    setLoading(true); setMsg(null);
    try {
      await api.statementSecrets.clearDob();
      setIsSet(false);
      setMsg({ ok: true, text: "Cleared." });
    } catch {
      setMsg({ ok: false, text: "Failed to clear." });
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <Label className="text-sm font-medium">Date of birth</Label>
        <Flag on={isSet} label={isSet ? "Set" : "Not set"} />
      </div>
      <p className="text-xs text-muted-foreground">
        Used to derive PDF passwords for ICICI, Axis, and HDFC CC statements.
        Stored encrypted — never returned to the browser.
      </p>
      <form onSubmit={save} className="flex gap-2">
        <Input
          type="date"
          value={dob}
          onChange={e => setDob(e.target.value)}
          className="h-8 text-sm w-44"
          required
        />
        <Button type="submit" size="sm" variant="secondary" disabled={loading || !dob}>
          Save
        </Button>
        {isSet && (
          <Button type="button" size="sm" variant="ghost" disabled={loading} onClick={clear}>
            Clear
          </Button>
        )}
      </form>
      {msg && (
        <p className={`text-xs ${msg.ok ? "text-green-600" : "text-destructive"}`}>{msg.text}</p>
      )}
    </div>
  );
}

function CardOverrideRow({ card }: { card: HoldingInfo }) {
  const [nameOnCard, setNameOnCard] = useState("");
  const [password, setPassword]     = useState("");
  const [showPw, setShowPw]         = useState(false);
  const [status, setStatus]         = useState(card.overrideStatus);
  const [loading, setLoading]       = useState(false);
  const [msg, setMsg]               = useState<{ ok: boolean; text: string } | null>(null);
  const [expanded, setExpanded]     = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!nameOnCard && !password) return;
    setLoading(true); setMsg(null);
    try {
      // Send only the fields the user actually filled in — an omitted field is
      // left untouched by the API (sending null would clear a previously-saved
      // value). "Clear all" is the explicit way to remove both.
      await api.statementSecrets.setHoldingOverride(card.id, {
        ...(nameOnCard ? { name_on_card: nameOnCard } : {}),
        ...(password ? { password } : {}),
      });
      setStatus({
        name_on_card_set: nameOnCard ? true : status.name_on_card_set,
        password_set:     password    ? true : status.password_set,
      });
      setNameOnCard(""); setPassword("");
      setMsg({ ok: true, text: "Saved." });
    } catch {
      setMsg({ ok: false, text: "Failed to save." });
    } finally {
      setLoading(false);
    }
  }

  async function clearAll() {
    setLoading(true); setMsg(null);
    try {
      await api.statementSecrets.clearHoldingOverride(card.id);
      setStatus({ name_on_card_set: false, password_set: false });
      setMsg({ ok: true, text: "Cleared." });
    } catch {
      setMsg({ ok: false, text: "Failed to clear." });
    } finally {
      setLoading(false);
    }
  }

  const hasAny = status.name_on_card_set || status.password_set;

  return (
    <div className="border rounded-md px-3 py-2 space-y-2">
      <div
        className="flex items-center justify-between cursor-pointer"
        onClick={() => setExpanded(v => !v)}
      >
        <span className="text-sm font-medium">
          {card.nickname}{card.institution ? ` — ${card.institution}` : ""}
        </span>
        <div className="flex items-center gap-3">
          <Flag on={status.name_on_card_set} label="Name" />
          <Flag on={status.password_set} label="Password" />
          <span className="text-xs text-muted-foreground">{expanded ? "▲" : "▼"}</span>
        </div>
      </div>

      {expanded && (
        <form onSubmit={save} className="space-y-2 pt-1 border-t">
          <div className="space-y-1">
            <Label className="text-xs">Name on the account/card</Label>
            <Input
              type="text"
              placeholder={status.name_on_card_set ? "(already set)" : "e.g. ROHAN VERMA"}
              value={nameOnCard}
              onChange={e => setNameOnCard(e.target.value)}
              className="h-8 text-sm"
            />
          </div>
          <div className="space-y-1">
            <Label className="text-xs">
              Statement password <span className="text-muted-foreground">(override — leave blank to use auto-derivation)</span>
            </Label>
            <div className="relative">
              <Input
                type={showPw ? "text" : "password"}
                placeholder={status.password_set ? "(already set)" : "Enter if auto-derivation fails"}
                value={password}
                onChange={e => setPassword(e.target.value)}
                className="h-8 text-sm pr-10"
                autoComplete="off"
              />
              <button type="button" onClick={() => setShowPw(v => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground" tabIndex={-1}>
                {showPw ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>
          <div className="flex gap-2">
            <Button type="submit" size="sm" variant="secondary"
              disabled={loading || (!nameOnCard && !password)}>
              Save
            </Button>
            {hasAny && (
              <Button type="button" size="sm" variant="ghost" disabled={loading} onClick={clearAll}>
                Clear all
              </Button>
            )}
          </div>
          {msg && (
            <p className={`text-xs ${msg.ok ? "text-green-600" : "text-destructive"}`}>{msg.text}</p>
          )}
        </form>
      )}
    </div>
  );
}

export function StatementUnlockCard({ dobSet, statementHoldings }: Props) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Lock className="h-4 w-4" />
          Statement unlock
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        <p className="text-xs text-muted-foreground">
          Banks protect statement PDFs with passwords derived from your personal details.
          Set your DOB here so FinOS can auto-derive passwords and ingest statements from email.
          Data is stored encrypted and never returned to the browser.
        </p>

        <DobSection initialSet={dobSet} />

        {statementHoldings.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-medium">Per-account overrides</p>
            <p className="text-xs text-muted-foreground">
              Optional. Set a name if it differs from your profile name (e.g. a card issued to
              a family member), or a customer-ID/password override for accounts whose statement
              doesn&apos;t use the standard name+DOB scheme (some combined bank statements need this).
              Leave blank to use auto-derivation.
            </p>
            <div className="space-y-2">
              {statementHoldings.map(holding => (
                <CardOverrideRow key={holding.id} card={holding} />
              ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
