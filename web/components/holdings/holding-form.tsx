"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { BankSelect } from "@/components/bank-select";
import type { Holding } from "@/lib/api";

// Stocks / mutual funds / US stocks are sync-only (Groww/IndMoney MCP, matched by
// metadata.isin / investment_code) — a manually-created one would have neither,
// so it'd show as a broken zero-quantity row and sync would create a duplicate
// alongside it instead of recognizing it. PPF/NPS/Gold have their own dedicated
// /investments/{type} pages (added via the `lockedType` prop below, which hides
// this dropdown entirely) — not offered as a generic /accounts type either, to
// keep one home per type. Editing an existing holding of any of these types
// still works since editMode hides this dropdown too.
export const HOLDING_TYPES = [
  { value: "savings_account", label: "Savings Account" },
  { value: "current_account", label: "Current Account" },
  { value: "credit_card",     label: "Credit Card" },
  { value: "wallet",          label: "Wallet" },
  { value: "fd",              label: "Fixed Deposit" },
  { value: "other",           label: "Other" },
];

// Real bank accounts — get account number + IFSC.
const BANK_TYPES = new Set(["savings_account", "current_account"]);
// PPF/NPS — get an optional account/PRAN number, no IFSC (not a bank transfer target).
const RETIREMENT_TYPES = new Set(["ppf", "nps"]);
// Institution/bank search makes sense for these; gold and freeform "other" don't have one.
const INSTITUTION_TYPES = new Set(["savings_account", "current_account", "fd", "credit_card", "wallet", "ppf", "nps"]);

export interface HoldingFormData {
  holding_type: string;
  nickname: string;
  institution: string;
  currency: string;
  is_asset: boolean;
  // Bank account fields
  account_number: string;
  ifsc_code: string;
  // CC fields
  last4: string;
  credit_limit: string;
  statement_day: string;
  due_days: string;
  // Gold & Silver fields
  metal: string;
  platform: string;
  quantity_grams: string;
  purity: string;
  form_type: string;
  invested_value: string;
  purchase_date: string;
  // NPS fields
  scheme_code: string;
  tier: string;
  units: string;
  // FD fields
  principal_amount: string;
  interest_rate: string;
  start_date: string;
  maturity_date: string;
  // PPF field
  opening_date: string;
}

const GOLD_PURITIES = ["24K", "22K", "18K", "999", "Other"];
const GOLD_FORMS = ["Digital", "Jewellery", "Coins", "Bar", "SGB", "Other"];
const GOLD_PLATFORMS = ["Paytm / MMTC-PAMP", "SafeGold", "Gullak", "Jar", "Physical", "SGB", "Other"];

function formDataToHolding(f: HoldingFormData) {
  const metadata: Record<string, unknown> = {};

  if (BANK_TYPES.has(f.holding_type)) {
    if (f.account_number) metadata.account_number = f.account_number;
    if (f.ifsc_code)      metadata.ifsc_code      = f.ifsc_code.toUpperCase();
  }
  if (RETIREMENT_TYPES.has(f.holding_type) && f.account_number) {
    metadata.account_number = f.account_number;
    if (f.holding_type === "nps") {
      metadata.pran_last4 = f.account_number.slice(-4);
    }
  }
  if (f.holding_type === "nps") {
    if (f.scheme_code) metadata.scheme_code = f.scheme_code.trim().toUpperCase();
    if (f.tier) metadata.tier = f.tier;
    if (f.units) {
      const u = parseFloat(f.units);
      metadata.units = u;
      metadata.quantity = u;
    }
    if (f.invested_value) metadata.invested_value = parseFloat(f.invested_value);
    const mAsset = f.nickname.match(/\bSCHEME\s+([ECGA])\b/i);
    if (mAsset) metadata.asset_class = mAsset[1].toUpperCase();
  }
  if (f.holding_type === "ppf" && f.opening_date) {
    metadata.opening_date = f.opening_date;
  }
  if (f.holding_type === "fd" && f.account_number) {
    metadata.account_number = f.account_number;
  }

  // last4 is stored for all account types — used by ingest matcher even when
  // the full account number isn't provided.
  if (f.last4) metadata.last4 = f.last4;

  if (f.holding_type === "credit_card") {
    if (f.credit_limit) metadata.credit_limit   = parseFloat(f.credit_limit);
    if (f.statement_day) metadata.statement_day = parseInt(f.statement_day);
    if (f.due_days)     metadata.due_days_after_statement = parseInt(f.due_days);
  }

  if (f.holding_type === "gold") {
    metadata.metal = f.metal || "gold";
    if (f.platform)       metadata.platform       = f.platform;
    if (f.quantity_grams) {
      const g = parseFloat(f.quantity_grams);
      metadata.quantity_grams = g;
      metadata.quantity = g;
    }
    if (f.purity)         metadata.purity         = f.purity;
    if (f.form_type)      metadata.form           = f.form_type;
    if (f.invested_value) {
      const iv = parseFloat(f.invested_value);
      metadata.invested_value = iv;
      const g = parseFloat(f.quantity_grams || "0");
      if (g > 0) metadata.average_price = Math.round((iv / g) * 100) / 100;
    }
    if (f.purchase_date) {
      metadata.purchase_date = f.purchase_date;
    }
  }

  if (f.holding_type === "fd") {
    if (f.principal_amount) metadata.principal_amount = parseFloat(f.principal_amount);
    if (f.interest_rate)    metadata.interest_rate    = parseFloat(f.interest_rate);
    if (f.start_date)       metadata.start_date       = f.start_date;
    if (f.maturity_date)    metadata.maturity_date    = f.maturity_date;
  }

  return {
    holding_type: f.holding_type,
    nickname:     f.nickname,
    institution:  INSTITUTION_TYPES.has(f.holding_type) ? (f.institution || null) : null,
    currency:     f.currency,
    is_asset:     f.holding_type !== "credit_card",
    metadata,
  };
}

function holdingToFormData(h: Holding): HoldingFormData {
  const m = h.metadata as Record<string, unknown>;
  return {
    holding_type:   h.holding_type,
    nickname:       h.nickname,
    institution:    h.institution ?? "",
    currency:       h.currency,
    is_asset:       h.is_asset,
    account_number: String(m?.account_number ?? ""),
    ifsc_code:      String(m?.ifsc_code ?? ""),
    last4:          String(m?.last4 ?? ""),
    credit_limit:   String(m?.credit_limit ?? ""),
    statement_day:  String(m?.statement_day ?? ""),
    due_days:       String(m?.due_days_after_statement ?? ""),
    metal:          String(m?.metal ?? "gold"),
    platform:       String(m?.platform ?? ""),
    quantity_grams: String(m?.quantity_grams ?? ""),
    purity:         String(m?.purity ?? ""),
    form_type:      String(m?.form ?? ""),
    invested_value: String(m?.invested_value ?? ""),
    purchase_date:  String(m?.purchase_date ?? ""),
    scheme_code:    String(m?.scheme_code ?? ""),
    tier:           String(m?.tier ?? "Tier I"),
    units:          String(m?.units ?? ""),
    principal_amount: String(m?.principal_amount ?? ""),
    interest_rate:    String(m?.interest_rate ?? ""),
    start_date:       String(m?.start_date ?? ""),
    maturity_date:    String(m?.maturity_date ?? ""),
    opening_date:     String(m?.opening_date ?? ""),
  };
}

interface Props {
  initial?: Holding;
  prefill?: Partial<HoldingFormData>;
  onSave: (data: ReturnType<typeof formDataToHolding>) => Promise<void>;
  onCancel: () => void;
  editMode?: boolean;
  /** Add-mode only: force this holding_type and hide the Type selector entirely. */
  lockedType?: string;
}

export function HoldingForm({ initial, prefill, onSave, onCancel, editMode = false, lockedType }: Props) {
  const [form, setForm] = useState<HoldingFormData>(
    initial ? holdingToFormData(initial) : {
      holding_type: lockedType ?? "savings_account",
      nickname: "", institution: "", currency: "INR", is_asset: true,
      account_number: "", ifsc_code: "",
      last4: "", credit_limit: "", statement_day: "", due_days: "",
      metal: "gold", platform: "", quantity_grams: "", purity: "", form_type: "", invested_value: "", purchase_date: "",
      scheme_code: "", tier: "Tier I", units: "",
      principal_amount: "", interest_rate: "", start_date: "", maturity_date: "",
      opening_date: "",
      ...prefill,
    }
  );
  const [loading, setLoading] = useState(false);
  const [error, setError]     = useState<string | null>(null);

  const isCC          = form.holding_type === "credit_card";
  const isWallet      = form.holding_type === "wallet";
  const isBank        = BANK_TYPES.has(form.holding_type);
  const isRetirement  = RETIREMENT_TYPES.has(form.holding_type);
  const isGold        = form.holding_type === "gold";
  const isFD          = form.holding_type === "fd";
  const isPPF         = form.holding_type === "ppf";
  const showInstitution = INSTITUTION_TYPES.has(form.holding_type);
  const set    = (k: keyof HoldingFormData) => (v: string) => setForm(f => ({ ...f, [k]: v }));

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await onSave(formDataToHolding(form));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4 mt-2">
      {/* Type — only in add mode, and only when not locked to a single type */}
      {!editMode && !lockedType && (
        <div className="space-y-1.5">
          <Label>Type</Label>
          <Select value={form.holding_type} onValueChange={set("holding_type")}>
            <SelectTrigger><SelectValue /></SelectTrigger>
            <SelectContent>
              {HOLDING_TYPES.map(t => <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      )}

      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-1.5 col-span-2">
          <Label>Nickname</Label>
          <Input
            placeholder={isCC ? "e.g. Axis Select CC" : isGold ? "e.g. Gold coins, SGB" : "e.g. Axis Salary Account"}
            value={form.nickname}
            onChange={e => set("nickname")(e.target.value)}
            required
          />
        </div>

        {showInstitution && (
          <div className="space-y-1.5 col-span-2">
            <Label htmlFor="institution">{isRetirement ? "Bank / POP (optional)" : "Bank / Institution"}</Label>
            <BankSelect
              id="institution"
              placeholder="Search e.g. Axis Bank"
              value={form.institution}
              onChange={set("institution")}
            />
          </div>
        )}

        {!editMode && (
          <div className="space-y-1.5">
            <Label>Currency</Label>
            <Select value={form.currency} onValueChange={set("currency")}>
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="INR">INR</SelectItem>
                <SelectItem value="USD">USD</SelectItem>
              </SelectContent>
            </Select>
          </div>
        )}
      </div>

      {/* Bank account fields */}
      {isBank && (
        <div className="border-t pt-4">
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-3">
            Account Details
          </p>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5 col-span-2">
              <Label>Account number</Label>
              <Input
                placeholder="e.g. 918010061390129"
                value={form.account_number}
                onChange={e => set("account_number")(e.target.value.replace(/\D/g, ""))}
              />
              <p className="text-xs text-muted-foreground">Stored locally, never shared.</p>
            </div>
            <div className="space-y-1.5 col-span-2">
              <Label>IFSC code</Label>
              <Input
                placeholder="e.g. UTIB0000131"
                value={form.ifsc_code}
                onChange={e => set("ifsc_code")(e.target.value.toUpperCase())}
                maxLength={11}
              />
            </div>
          </div>
        </div>
      )}

      {/* PPF / NPS account number */}
      {isRetirement && (
        <div className="border-t pt-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <Label>{form.holding_type === "nps" ? "PRAN (optional)" : "PPF account number (optional)"}</Label>
              <Input
                placeholder={form.holding_type === "nps" ? "e.g. 110034567890" : "e.g. 1234567890123"}
                value={form.account_number}
                onChange={e => set("account_number")(e.target.value.replace(/\s/g, ""))}
                maxLength={form.holding_type === "nps" ? 12 : undefined}
              />
            </div>
            {form.holding_type === "nps" && (
              <>
                <div className="space-y-1.5">
                  <Label>Tier</Label>
                  <Select value={form.tier || "Tier I"} onValueChange={set("tier")}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="Tier I">Tier I</SelectItem>
                      <SelectItem value="Tier II">Tier II</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label>Scheme Code (npsnav.in)</Label>
                  <Input
                    placeholder="e.g. SM008018"
                    value={form.scheme_code}
                    onChange={e => set("scheme_code")(e.target.value.toUpperCase())}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label>Units</Label>
                  <Input
                    type="number" min={0} step="0.0001"
                    placeholder="e.g. 1848.5924"
                    value={form.units}
                    onChange={e => set("units")(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5 col-span-2">
                  <Label>Total Invested / Contribution (₹, optional)</Label>
                  <Input
                    type="number" min={0} step="0.01"
                    placeholder="e.g. 75000"
                    value={form.invested_value}
                    onChange={e => set("invested_value")(e.target.value)}
                  />
                </div>
              </>
            )}
            {isPPF && (
              <div className="space-y-1.5">
                <Label>Opening date (optional)</Label>
                <Input
                  type="date"
                  value={form.opening_date}
                  onChange={e => set("opening_date")(e.target.value)}
                />
                <p className="text-xs text-muted-foreground">PPF matures 15 years from opening.</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Credit card fields */}
      {isCC && (
        <div className="border-t pt-4">
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-3">
            Credit Card Details
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <Label>Last 4 digits</Label>
              <Input
                placeholder="e.g. 1689"
                maxLength={4}
                value={form.last4}
                onChange={e => set("last4")(e.target.value.replace(/\D/g, ""))}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Credit limit (₹)</Label>
              <Input
                type="number"
                placeholder="e.g. 725000"
                value={form.credit_limit}
                onChange={e => set("credit_limit")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Statement day</Label>
              <Input
                type="number" min={1} max={31}
                placeholder="Day of month (e.g. 3)"
                value={form.statement_day}
                onChange={e => set("statement_day")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Payment due (days after statement)</Label>
              <Input
                type="number" min={1} max={60}
                placeholder="e.g. 20"
                value={form.due_days}
                onChange={e => set("due_days")(e.target.value)}
              />
            </div>
          </div>
        </div>
      )}

      {/* Wallet fields */}
      {isWallet && (
        <div className="border-t pt-4">
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-3">
            Wallet Details
          </p>
          <div className="space-y-1.5">
            <Label>Card last 4 digits (optional)</Label>
            <Input
              placeholder="e.g. 1440"
              maxLength={4}
              value={form.last4}
              onChange={e => set("last4")(e.target.value.replace(/\D/g, ""))}
            />
            <p className="text-xs text-muted-foreground">
              Only if this wallet has a physical/virtual card (e.g. Pluxee) — leave blank
              for balance-only wallets like Amazon Pay or Airtel Wallet.
            </p>
          </div>
        </div>
      )}

      {/* FD fields */}
      {isFD && (
        <div className="border-t pt-4">
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-3">
            Fixed Deposit Details
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1.5 col-span-2">
              <Label>FD account / receipt number (optional)</Label>
              <Input
                placeholder="e.g. FD0012345678"
                value={form.account_number}
                onChange={e => set("account_number")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Principal amount (₹)</Label>
              <Input
                type="number" min={0} step="0.01"
                placeholder="e.g. 100000"
                value={form.principal_amount}
                onChange={e => set("principal_amount")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Interest rate (% p.a.)</Label>
              <Input
                type="number" min={0} step="0.01"
                placeholder="e.g. 7.1"
                value={form.interest_rate}
                onChange={e => set("interest_rate")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Start date</Label>
              <Input
                type="date"
                value={form.start_date}
                onChange={e => set("start_date")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Maturity date</Label>
              <Input
                type="date"
                value={form.maturity_date}
                onChange={e => set("maturity_date")(e.target.value)}
              />
            </div>
          </div>
          <p className="text-xs text-muted-foreground mt-3">
            Principal isn&apos;t the live balance — use &quot;Update Balance&quot; after creating
            this FD to record its current value (principal + accrued interest).
          </p>
        </div>
      )}

      {/* Gold & Silver fields */}
      {isGold && (
        <div className="border-t pt-4">
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-3">
            Gold &amp; Silver Details
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <Label>Metal</Label>
              <Select value={form.metal || "gold"} onValueChange={set("metal")}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="gold">Gold</SelectItem>
                  <SelectItem value="silver">Silver</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>Platform / Brand (optional)</Label>
              <Select value={form.platform} onValueChange={set("platform")}>
                <SelectTrigger><SelectValue placeholder="Select platform" /></SelectTrigger>
                <SelectContent>
                  {GOLD_PLATFORMS.map(p => <SelectItem key={p} value={p}>{p}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>Quantity (grams)</Label>
              <Input
                type="number" min={0} step="0.0001"
                placeholder="e.g. 5.1234"
                value={form.quantity_grams}
                onChange={e => set("quantity_grams")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Invested Amount (₹, optional)</Label>
              <Input
                type="number" min={0} step="0.01"
                placeholder="e.g. 5000"
                value={form.invested_value}
                onChange={e => set("invested_value")(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Purity (optional)</Label>
              <Select value={form.purity} onValueChange={set("purity")}>
                <SelectTrigger><SelectValue placeholder="Select purity" /></SelectTrigger>
                <SelectContent>
                  {GOLD_PURITIES.map(p => <SelectItem key={p} value={p}>{p}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>Form (optional)</Label>
              <Select value={form.form_type} onValueChange={set("form_type")}>
                <SelectTrigger><SelectValue placeholder="Select form" /></SelectTrigger>
                <SelectContent>
                  {GOLD_FORMS.map(f => <SelectItem key={f} value={f}>{f}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            {!editMode && (
              <div className="space-y-1.5">
                <Label>Purchase Date (optional)</Label>
                <Input
                  type="date"
                  value={form.purchase_date}
                  onChange={e => set("purchase_date")(e.target.value)}
                />
              </div>
            )}
          </div>
          <p className="text-xs text-muted-foreground mt-3">
            Value is auto-priced daily from live India retail rates and tracks Invested vs. Current P&amp;L.
          </p>
        </div>
      )}

      {error && <p className="text-sm text-destructive">{error}</p>}

      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
        <Button type="submit" disabled={loading}>
          {loading ? "Saving..." : editMode ? "Save Changes" : "Add Account"}
        </Button>
      </div>
    </form>
  );
}
