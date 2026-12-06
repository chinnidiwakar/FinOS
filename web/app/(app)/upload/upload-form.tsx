"use client";
import { useState, useRef } from "react";
import { useRouter } from "next/navigation";
import { Upload, CheckCircle2, AlertCircle, KeyRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select, SelectContent, SelectGroup, SelectItem,
  SelectLabel, SelectSeparator, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { BankBadge } from "@/components/bank-badge";
import { api, type Holding, type PPFStatementSyncResult } from "@/lib/api";
import { cn } from "@/lib/utils";

interface Props {
  holdings: Holding[];
}

type State = "idle" | "uploading" | "success" | "error";
type Mode  = "statement" | "ppf";

// Group definitions — order matters for display. PPF/NPS/Gold aren't here —
// they don't go through this generic transaction-statement upload at all
// (PPF gets its own "ppf" mode below; NPS/Gold have no statement parser).
const GROUPS: { label: string; types: string[] }[] = [
  { label: "Savings & Bank Accounts", types: ["savings_account", "current_account"] },
  { label: "Credit Cards",            types: ["credit_card"] },
  { label: "Investments",             types: ["mutual_fund", "stock", "fd", "us_stock"] },
  { label: "Other",                   types: ["other"] },
];

function groupHoldings(holdings: Holding[]) {
  const used = new Set<string>();
  const result: { label: string; items: Holding[] }[] = [];

  for (const g of GROUPS) {
    const items = holdings.filter(h => g.types.includes(h.holding_type));
    if (items.length > 0) {
      result.push({ label: g.label, items });
      items.forEach(h => used.add(h.id));
    }
  }

  const rest = holdings.filter(h => !used.has(h.id));
  if (rest.length > 0) result.push({ label: "Other", items: rest });

  return result;
}

function fmt(n: number) {
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(1)}L`;
  return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

export function UploadForm({ holdings }: Props) {
  const router = useRouter();
  const fileRef = useRef<HTMLInputElement>(null);
  const [mode, setMode]         = useState<Mode>("statement");
  const [holdingId, setHoldingId] = useState("");
  const [file, setFile]           = useState<File | null>(null);
  const [password, setPassword]   = useState("");
  const [state, setState]         = useState<State>("idle");
  const [message, setMessage]     = useState("");

  function switchMode(m: Mode) {
    setMode(m);
    setFile(null);
    setPassword("");
    setState("idle");
    setMessage("");
    if (fileRef.current) fileRef.current.value = "";
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    if (mode === "statement" && !holdingId) return;
    setState("uploading");
    setMessage("");

    try {
      if (mode === "statement") {
        const result = await api.statements.upload(file, holdingId, password || undefined);
        setState("success");
        setMessage(
          `Imported ${result.inserted} new transactions (${result.skipped} duplicates skipped) via ${result.parser_label ?? result.parser}.`
        );
      } else {
        const result: PPFStatementSyncResult = await api.investments.syncPpfStatement(file, password || undefined);
        setState("success");
        setMessage(
          `Synced ${result.rows_synced} statement row(s) into your PPF holding ` +
          `(${result.created ? "created new" : "updated existing"}). ` +
          `Balance ${fmt(result.closing_balance)} as of ${result.as_of}.`
        );
      }
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      router.refresh();
    } catch (err) {
      setState("error");
      setMessage(err instanceof Error ? err.message : "Upload failed");
    }
  }

  const groups = groupHoldings(holdings);
  const showPassword = file && (mode === "ppf" || /\.(pdf|xlsx)$/i.test(file.name));
  const showPasswordHint = file && /\.pdf$/i.test(file.name) && mode === "statement";

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {/* Mode toggle */}
      <div className="flex rounded-md border overflow-hidden text-sm">
        {(["statement", "ppf"] as Mode[]).map((m, i) => (
          <button
            key={m}
            type="button"
            onClick={() => switchMode(m)}
            className={cn(
              "flex-1 px-4 py-2 transition-colors",
              i > 0 && "border-l",
              mode === m
                ? "bg-primary text-primary-foreground font-medium"
                : "hover:bg-muted text-muted-foreground"
            )}
          >
            {m === "statement" ? "Bank Statement" : "PPF Statement"}
          </button>
        ))}
      </div>

      {/* Account selector — only for bank statements */}
      {mode === "statement" && (
        holdings.length === 0 ? (
          <div className="rounded-md border border-dashed p-6 text-center text-muted-foreground text-sm">
            No accounts found.{" "}
            <a href="/accounts" className="text-primary underline">Add an account</a>{" "}
            before uploading a statement.
          </div>
        ) : (
          <div className="space-y-1.5">
            <Label>Account</Label>
            <Select value={holdingId} onValueChange={setHoldingId}>
              <SelectTrigger>
                <SelectValue placeholder="Select an account..." />
              </SelectTrigger>
              <SelectContent>
                {groups.map((g, gi) => (
                  <SelectGroup key={g.label}>
                    {gi > 0 && <SelectSeparator />}
                    <SelectLabel className="text-xs text-muted-foreground px-2 py-1.5">
                      {g.label}
                    </SelectLabel>
                    {g.items.map(h => (
                      <SelectItem key={h.id} value={h.id}>
                        <div className="flex items-center gap-2">
                          <BankBadge institution={h.institution} />
                          <span>{h.nickname}</span>
                        </div>
                      </SelectItem>
                    ))}
                  </SelectGroup>
                ))}
              </SelectContent>
            </Select>
          </div>
        )
      )}

      {/* PPF mode hint */}
      {mode === "ppf" && (
        <p className="text-sm text-muted-foreground">
          HDFC PPF statement only, for now (Net Banking → PPF account → Statement → PDF).
          Matched to your PPF holding by account number, created automatically if none exists —
          no account selection needed. Backfills your balance history from every row in the statement.
        </p>
      )}

      {/* File drop zone */}
      <div className="space-y-1.5">
        <Label>Statement file</Label>
        <div
          className="flex flex-col items-center justify-center gap-2 rounded-md border border-dashed p-8 cursor-pointer hover:bg-muted/20 transition-colors"
          onClick={() => fileRef.current?.click()}
        >
          <Upload className="h-6 w-6 text-muted-foreground" />
          {file ? (
            <p className="text-sm font-medium">{file.name}</p>
          ) : (
            <p className="text-sm text-muted-foreground">Click to select a file</p>
          )}
          <p className="text-xs text-muted-foreground">
            {mode === "ppf" ? "PDF" : "PDF · CSV · XLSX · TXT"}
          </p>
        </div>
        <input
          ref={fileRef}
          type="file"
          className="hidden"
          accept={mode === "ppf" ? ".pdf" : ".pdf,.csv,.xlsx,.txt"}
          onChange={e => { setFile(e.target.files?.[0] ?? null); setPassword(""); }}
        />
      </div>

      {/* Password */}
      {showPassword && (
        <div className="space-y-1.5">
          <Label htmlFor="stmt-password" className="flex items-center gap-1.5">
            <KeyRound className="h-3.5 w-3.5" />
            Password
            {(mode === "statement" || mode === "ppf") && (
              <span className="text-muted-foreground font-normal">(if protected)</span>
            )}
          </Label>
          <Input
            id="stmt-password"
            type="password"
            value={password}
            onChange={e => setPassword(e.target.value)}
            placeholder={mode === "ppf" ? "Usually none for HDFC" : "e.g. NAME01011990"}
            autoComplete="off"
          />
          {showPasswordHint && (
            <p className="text-xs text-muted-foreground">
              Optional — we first try unlocking with your date of birth and the card&apos;s
              last 4 digits (set both in Settings / Accounts). Only enter a password if
              that doesn&apos;t work.
            </p>
          )}
        </div>
      )}

      {state === "success" && (
        <div className="flex items-start gap-2 rounded-md bg-green-50 border border-green-200 p-3 text-sm text-green-800 dark:bg-green-950/30 dark:border-green-900 dark:text-green-300">
          <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0" />
          {message}
        </div>
      )}
      {state === "error" && (
        <div className="flex items-start gap-2 rounded-md bg-destructive/10 border border-destructive/20 p-3 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          {message}
        </div>
      )}

      <Button
        type="submit"
        disabled={!file || (mode === "statement" && !holdingId) || state === "uploading"}
        className="w-full"
      >
        {state === "uploading"
          ? "Uploading..."
          : mode === "ppf" ? "Sync PPF Balance"
          : "Import Transactions"}
      </Button>
    </form>
  );
}
