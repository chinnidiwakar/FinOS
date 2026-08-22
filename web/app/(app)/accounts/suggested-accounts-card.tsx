"use client";

import { useState } from "react";
import { AlertTriangle, CreditCard, Building2, ChevronDown, ChevronUp, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AddHoldingDialog } from "@/components/holdings/add-holding-dialog";
import { api } from "@/lib/api";
import type { UnknownAccount } from "@/lib/api";
import { formatINR } from "@/lib/utils";

function kindLabel(k: string) {
  return k === "credit_card" ? "Credit Card" : "Savings Account";
}

function KindIcon({ kind }: { kind: string }) {
  return kind === "credit_card"
    ? <CreditCard className="h-3.5 w-3.5 text-muted-foreground" />
    : <Building2  className="h-3.5 w-3.5 text-muted-foreground" />;
}

function prefillFor(a: UnknownAccount) {
  return {
    holding_type: a.account_kind,
    institution:  a.institution,
    nickname:     a.suggested_nickname,
    currency:     "INR",
    last4:        a.last4,
  };
}

function formatLastSeen(iso: string) {
  const d = new Date(iso);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function AccountRow({ a, onDismiss }: { a: UnknownAccount; onDismiss: (bank: string, last4: string) => void }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rounded-lg border bg-background overflow-hidden">
      <div className="flex items-center justify-between gap-3 px-4 py-3">
        <div className="flex items-center gap-3 min-w-0">
          <KindIcon kind={a.account_kind} />
          <div className="min-w-0">
            <p className="text-sm font-medium truncate">
              {a.institution}
              <span className="text-muted-foreground font-normal ml-1.5">...{a.last4}</span>
            </p>
            <p className="text-xs text-muted-foreground">
              {kindLabel(a.account_kind)}
              {" · "}
              {a.count} missed txn{a.count > 1 ? "s" : ""}
              {a.sample_amount && a.sample_direction && (
                <span className="ml-1">
                  (latest: {a.sample_direction === "debit" ? "−" : "+"}
                  {formatINR(parseFloat(a.sample_amount))})
                </span>
              )}
              {" · "}
              <span>last seen {formatLastSeen(a.last_seen)}</span>
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            onClick={() => setExpanded(v => !v)}
            className="text-xs text-muted-foreground flex items-center gap-0.5 hover:text-foreground transition-colors"
            title="Why is this shown?"
          >
            Why?
            {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
          <AddHoldingDialog
            prefill={prefillFor(a)}
            trigger={
              <Button size="sm" variant="outline" className="text-blue-700 dark:text-blue-400 border-blue-400 dark:border-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/30">
                Add account
              </Button>
            }
          />
          <Button
            size="sm"
            variant="ghost"
            className="text-muted-foreground hover:text-destructive"
            title="Dismiss — not a real account"
            onClick={() => onDismiss(a.bank, a.last4)}
          >
            <X className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {expanded && (
        <div className="px-4 pb-3 border-t bg-muted/30 space-y-2">
          <div className="mt-2">
            {a.sample_subject && (
              <p className="text-xs">
                <span className="text-muted-foreground font-medium">Subject: </span>
                <span className="font-medium">{a.sample_subject}</span>
              </p>
            )}
            {a.sample_sender && (
              <p className="text-xs text-muted-foreground">
                From: <span className="font-mono">{a.sample_sender}</span>
              </p>
            )}
          </div>
          {a.sample_raw_body ? (
            <pre className="text-xs bg-background border rounded p-2 whitespace-pre-wrap break-words font-mono max-h-40 overflow-y-auto">
              {a.sample_raw_body}
            </pre>
          ) : (
            <p className="text-xs text-muted-foreground italic">No message body stored for this entry.</p>
          )}
          <p className="text-xs text-muted-foreground">
            FinOS detected account digits <span className="font-mono font-medium">...{a.last4}</span> in this message
            but found no matching {kindLabel(a.account_kind).toLowerCase()} in your holdings.
            If this isn&apos;t a real account, the message was likely parsed incorrectly — you can ignore it.
          </p>
        </div>
      )}
    </div>
  );
}

export function SuggestedAccountsCard({ accounts: initial }: { accounts: UnknownAccount[] }) {
  const [accounts, setAccounts] = useState(initial);

  function dismiss(bank: string, last4: string) {
    setAccounts(prev => prev.filter(a => !(a.bank === bank && a.last4 === last4)));
    api.ingest.dismissUnknownAccount(bank, last4).catch(() => {
      // re-add on failure
      setAccounts(prev => [...prev, initial.find(a => a.bank === bank && a.last4 === last4)!]);
    });
  }

  if (accounts.length === 0) return null;

  return (
    <Card className="border-blue-500/30 bg-blue-50/50 dark:bg-blue-950/20">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base text-blue-700 dark:text-blue-400">
          <AlertTriangle className="h-4 w-4" />
          Transactions from untracked accounts
          <Badge variant="outline" className="ml-auto text-blue-700 dark:text-blue-400 border-blue-500/40">
            {accounts.length} account{accounts.length > 1 ? "s" : ""} detected
          </Badge>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-xs text-muted-foreground mb-4">
          FinOS received SMS or email alerts mentioning these account numbers, but they aren&apos;t
          in your holdings yet. Click <strong>Why?</strong> to see what triggered it, or dismiss if it&apos;s a false positive.
        </p>
        <div className="space-y-3">
          {accounts.map((a, i) => (
            <AccountRow key={i} a={a} onDismiss={dismiss} />
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
