"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Shield, Plus, HeartPulse, Umbrella, AlertTriangle, CheckCircle2,
  Clock, Users, CalendarClock, ChevronRight,
} from "lucide-react";
import { api, type InsuranceDashboard, type InsurancePolicy, type InsurancePolicyCreate } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { formatINR, formatDate } from "@/lib/utils";

type TabKey = "overview" | "all" | "health" | "life" | "verification";

const POLICY_TYPES_BY_CATEGORY: Record<"health" | "life" | "other", { value: string; label: string }[]> = {
  health: [
    { value: "individual_health", label: "Individual Health" },
    { value: "family_floater", label: "Family Floater" },
    { value: "senior_citizen", label: "Senior Citizen" },
    { value: "top_up", label: "Top-up" },
    { value: "super_top_up", label: "Super Top-up" },
  ],
  life: [
    { value: "term_life", label: "Term Life" },
    { value: "whole_life", label: "Whole Life" },
    { value: "endowment", label: "Endowment" },
    { value: "money_back", label: "Money Back" },
    { value: "ulip", label: "ULIP" },
    { value: "pension_annuity", label: "Pension / Annuity" },
  ],
  other: [
    { value: "personal_accident", label: "Personal Accident" },
    { value: "critical_illness", label: "Critical Illness" },
    { value: "other", label: "Other Insurance" },
  ],
};

const TYPE_LABEL: Record<string, string> = Object.values(POLICY_TYPES_BY_CATEGORY)
  .flat()
  .reduce<Record<string, string>>((acc, item) => {
    acc[item.value] = item.label;
    return acc;
  }, {});

const FREQ_LABEL: Record<string, string> = {
  monthly: "Monthly",
  quarterly: "Quarterly",
  half_yearly: "Half-yearly",
  yearly: "Yearly",
  single: "Single",
};

const VERIFICATION_STYLE: Record<string, { label: string; cls: string }> = {
  verified:            { label: "Verified",         cls: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300" },
  recently_updated:    { label: "Recently updated", cls: "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300" },
  review_due:          { label: "Review due",       cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300" },
  conflicting_data:    { label: "Conflicting data", cls: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300" },
  expired_information: { label: "Expired info",     cls: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300" },
  unverified:          { label: "Unverified",       cls: "bg-muted text-muted-foreground" },
  unknown:             { label: "Unknown",          cls: "bg-muted text-muted-foreground" },
};

const POLICY_STATUS_STYLE: Record<string, string> = {
  active:      "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
  lapsed:      "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300",
  surrendered: "bg-muted text-muted-foreground",
  matured:     "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300",
  cancelled:   "bg-muted text-muted-foreground",
  unknown:     "bg-muted text-muted-foreground",
};

function PolicyCard({ p }: { p: InsurancePolicy }) {
  const vStyle = VERIFICATION_STYLE[p.verification_status] ?? VERIFICATION_STYLE.unverified;
  const sStyle = POLICY_STATUS_STYLE[p.policy_status] ?? POLICY_STATUS_STYLE.unknown;
  return (
    <Link href={`/insurance/${p.id}`} className="block group">
      <Card className="h-full transition-colors group-hover:border-primary/40">
        <CardContent className="p-4 space-y-3">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="text-xs font-medium text-muted-foreground">{p.provider}</p>
              <h3 className="font-semibold text-sm truncate group-hover:text-primary transition-colors">
                {p.policy_name}
              </h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                {TYPE_LABEL[p.policy_type] ?? p.policy_type}
                {p.policy_number_masked ? ` · ${p.policy_number_masked}` : ""}
              </p>
            </div>
            <ChevronRight className="h-4 w-4 text-muted-foreground shrink-0 mt-1" />
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs pt-1 border-t">
            <div>
              <span className="text-muted-foreground block text-[10px] uppercase">Sum Assured</span>
              <span className="font-mono font-semibold">
                {p.sum_assured ? formatINR(parseFloat(p.sum_assured)) : "—"}
              </span>
            </div>
            <div>
              <span className="text-muted-foreground block text-[10px] uppercase">Premium</span>
              <span className="font-mono font-medium">
                {p.premium_amount
                  ? `${formatINR(parseFloat(p.premium_amount))} · ${FREQ_LABEL[p.premium_frequency] ?? p.premium_frequency}`
                  : "—"}
              </span>
            </div>
            <div>
              <span className="text-muted-foreground block text-[10px] uppercase">Owner</span>
              <span className="truncate block">{p.policy_owner}</span>
            </div>
            <div>
              <span className="text-muted-foreground block text-[10px] uppercase">Next Due</span>
              <span>{p.next_premium_date ? formatDate(p.next_premium_date) : "—"}</span>
            </div>
          </div>

          <div className="flex items-center justify-between gap-2 pt-1 flex-wrap">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${sStyle}`}>
                {p.policy_status}
              </span>
              <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${vStyle.cls}`}>
                {vStyle.label}
              </span>
            </div>
            {p.member_count > 0 && (
              <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                <Users className="h-3 w-3" /> {p.member_count}
              </span>
            )}
          </div>
        </CardContent>
      </Card>
    </Link>
  );
}

export function InsuranceClient({
  initialDashboard,
  initialPolicies,
}: {
  initialDashboard: InsuranceDashboard;
  initialPolicies: InsurancePolicy[];
}) {
  const router = useRouter();
  const [tab, setTab] = useState<TabKey>("overview");
  const [showAdd, setShowAdd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [category, setCategory] = useState<"health" | "life" | "other">("health");
  const [policyType, setPolicyType] = useState("family_floater");
  const [provider, setProvider] = useState("");
  const [policyName, setPolicyName] = useState("");
  const [policyNumber, setPolicyNumber] = useState("");
  const [policyOwner, setPolicyOwner] = useState("");
  const [sumAssured, setSumAssured] = useState("");
  const [premiumAmount, setPremiumAmount] = useState("");
  const [premiumFrequency, setPremiumFrequency] = useState("yearly");
  const [nextPremiumDate, setNextPremiumDate] = useState("");
  const [planName, setPlanName] = useState("");
  const [planNumber, setPlanNumber] = useState("");

  function onCategoryChange(cat: "health" | "life" | "other") {
    setCategory(cat);
    setPolicyType(POLICY_TYPES_BY_CATEGORY[cat][0].value);
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!provider.trim() || !policyName.trim() || !policyOwner.trim()) {
      setError("Provider, policy name, and owner are required.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const payload: InsurancePolicyCreate = {
        provider: provider.trim(),
        policy_name: policyName.trim(),
        policy_number: policyNumber.trim() || null,
        policy_category: category,
        policy_type: policyType,
        policy_owner: policyOwner.trim(),
        sum_assured: sumAssured ? sumAssured : null,
        premium_amount: premiumAmount ? premiumAmount : null,
        premium_frequency: premiumFrequency,
        next_premium_date: nextPremiumDate || null,
        life_details: category === "life" && (planName || planNumber)
          ? { plan_name: planName || null, plan_number: planNumber || null }
          : null,
      };
      await api.insurance.createPolicy(payload);
      setShowAdd(false);
      setProvider(""); setPolicyName(""); setPolicyNumber(""); setPolicyOwner("");
      setSumAssured(""); setPremiumAmount(""); setNextPremiumDate(""); setPlanName(""); setPlanNumber("");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save policy");
    } finally {
      setBusy(false);
    }
  }

  const healthPolicies = initialPolicies.filter(p => p.policy_category === "health");
  const lifePolicies = initialPolicies.filter(p => p.policy_category === "life");
  const needsReview = initialPolicies.filter(p => p.verification_status !== "verified");

  const visiblePolicies =
    tab === "health" ? healthPolicies :
    tab === "life" ? lifePolicies :
    tab === "verification" ? needsReview :
    initialPolicies;

  return (
    <div className="space-y-6 max-w-5xl">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-xl font-semibold tracking-tight flex items-center gap-2">
            <Shield className="h-5 w-5" /> Insurance &amp; Policies
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Health, term life, and LIC coverage tracked separately from net worth, with field-level source provenance.
          </p>
        </div>
        <Button size="sm" onClick={() => setShowAdd(v => !v)}>
          <Plus className="h-4 w-4 mr-1" /> {showAdd ? "Close" : "Add policy"}
        </Button>
      </div>

      {showAdd && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Add Insurance Policy (Manual Entry)</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreate} className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Category</label>
                <Select value={category} onValueChange={(v) => onCategoryChange(v as "health" | "life" | "other")}>
                  <SelectTrigger className="h-9 mt-1"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="health">Health</SelectItem>
                    <SelectItem value="life">Life &amp; LIC</SelectItem>
                    <SelectItem value="other">Other (Accident / CI)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Policy Type</label>
                <Select value={policyType} onValueChange={setPolicyType}>
                  <SelectTrigger className="h-9 mt-1"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {POLICY_TYPES_BY_CATEGORY[category].map(t => (
                      <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Provider / Insurer</label>
                <Input className="h-9 mt-1" value={provider} onChange={e => setProvider(e.target.value)} placeholder="LIC / HDFC ERGO / Star Health" />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Policy Name</label>
                <Input className="h-9 mt-1" value={policyName} onChange={e => setPolicyName(e.target.value)} placeholder="Optima Secure / Jeevan Anand" />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Policy Number (masked in UI)</label>
                <Input className="h-9 mt-1" value={policyNumber} onChange={e => setPolicyNumber(e.target.value)} placeholder="Optional" />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Policy Owner</label>
                <Input className="h-9 mt-1" value={policyOwner} onChange={e => setPolicyOwner(e.target.value)} placeholder="Self / Family member" />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Sum Assured / Cover (₹)</label>
                <Input className="h-9 mt-1" type="number" min="0" step="0.01" value={sumAssured} onChange={e => setSumAssured(e.target.value)} placeholder="1000000" />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Premium Amount (₹)</label>
                <Input className="h-9 mt-1" type="number" min="0" step="0.01" value={premiumAmount} onChange={e => setPremiumAmount(e.target.value)} placeholder="18500" />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Frequency</label>
                <Select value={premiumFrequency} onValueChange={setPremiumFrequency}>
                  <SelectTrigger className="h-9 mt-1"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="monthly">Monthly</SelectItem>
                    <SelectItem value="quarterly">Quarterly</SelectItem>
                    <SelectItem value="half_yearly">Half-yearly</SelectItem>
                    <SelectItem value="yearly">Yearly</SelectItem>
                    <SelectItem value="single">Single Premium</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Next Premium Due</label>
                <Input className="h-9 mt-1" type="date" value={nextPremiumDate} onChange={e => setNextPremiumDate(e.target.value)} />
              </div>
              {category === "life" && (
                <>
                  <div>
                    <label className="text-[11px] font-medium text-muted-foreground">Plan Name (LIC / Life)</label>
                    <Input className="h-9 mt-1" value={planName} onChange={e => setPlanName(e.target.value)} placeholder="New Jeevan Anand" />
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-muted-foreground">Plan Number</label>
                    <Input className="h-9 mt-1" value={planNumber} onChange={e => setPlanNumber(e.target.value)} placeholder="915" />
                  </div>
                </>
              )}
              <div className="sm:col-span-3 flex items-center justify-between pt-2">
                <p className="text-xs text-muted-foreground">
                  Manual entries start as <Badge variant="secondary">Unverified</Badge> until backed by an official schedule or notice.
                </p>
                <div className="flex items-center gap-2">
                  {error && <span className="text-xs text-destructive">{error}</span>}
                  <Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Save policy"}</Button>
                </div>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {/* Portfolio Summary */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Card>
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <HeartPulse className="h-4 w-4 text-rose-500" /> Health Cover
            </div>
            <p className="text-xl font-bold font-mono mt-1">
              {formatINR(parseFloat(initialDashboard.total_health_cover))}
            </p>
            <p className="text-[11px] text-muted-foreground mt-0.5">
              {healthPolicies.length} polic{healthPolicies.length === 1 ? "y" : "ies"} · {initialDashboard.covered_members_count} members
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Umbrella className="h-4 w-4 text-indigo-500" /> Life Sum Assured
            </div>
            <p className="text-xl font-bold font-mono mt-1">
              {formatINR(parseFloat(initialDashboard.total_life_cover))}
            </p>
            <p className="text-[11px] text-muted-foreground mt-0.5">
              {lifePolicies.length} polic{lifePolicies.length === 1 ? "y" : "ies"} · Coverage only
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <CalendarClock className="h-4 w-4 text-amber-500" /> Annual Commitment
            </div>
            <p className="text-xl font-bold font-mono mt-1">
              {formatINR(parseFloat(initialDashboard.annual_premium_commitment))}
            </p>
            <p className="text-[11px] text-muted-foreground mt-0.5">
              {initialDashboard.active_policies} active · {parseFloat(initialDashboard.single_premium_total) > 0
                ? `+ ${formatINR(parseFloat(initialDashboard.single_premium_total))} single`
                : "Recurring annualized"}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              {initialDashboard.unverified_policies + initialDashboard.review_due_policies > 0
                ? <AlertTriangle className="h-4 w-4 text-amber-500" />
                : <CheckCircle2 className="h-4 w-4 text-emerald-500" />}
              Data Freshness
            </div>
            <p className="text-xl font-bold font-mono mt-1">
              {initialDashboard.verified_policies}/{initialDashboard.total_policies}
            </p>
            <p className="text-[11px] text-muted-foreground mt-0.5">
              Verified · {initialDashboard.unverified_policies} unverified
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Tabs */}
      <div className="flex gap-1.5 flex-wrap border-b pb-2">
        {([
          { key: "overview", label: "Overview" },
          { key: "all", label: `All Policies (${initialPolicies.length})` },
          { key: "health", label: `Health (${healthPolicies.length})` },
          { key: "life", label: `Life & LIC (${lifePolicies.length})` },
          { key: "verification", label: `Data Verification (${needsReview.length})` },
        ] as { key: TabKey; label: string }[]).map(t => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
              tab === t.key
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground hover:bg-accent"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-2">
                <Clock className="h-4 w-4 text-amber-500" /> Upcoming Premiums (60 days)
              </CardTitle>
            </CardHeader>
            <CardContent>
              {initialDashboard.upcoming_premiums.length === 0 ? (
                <p className="text-xs text-muted-foreground py-3">No premiums due in the next 60 days.</p>
              ) : (
                <div className="divide-y">
                  {initialDashboard.upcoming_premiums.map(p => (
                    <Link key={p.id} href={`/insurance/${p.id}`} className="flex items-center justify-between py-2 text-xs hover:bg-muted/30 rounded px-1">
                      <div>
                        <p className="font-medium">{p.policy_name}</p>
                        <p className="text-muted-foreground">{p.provider} · Due {p.next_premium_date ? formatDate(p.next_premium_date) : "—"}</p>
                      </div>
                      <span className="font-mono font-semibold">
                        {p.premium_amount ? formatINR(parseFloat(p.premium_amount)) : "—"}
                      </span>
                    </Link>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-muted-foreground" /> Data Quality Summary
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              <div className="flex justify-between"><span>Verified policies</span><span className="font-mono font-medium">{initialDashboard.verified_policies}</span></div>
              <div className="flex justify-between"><span>Review due</span><span className="font-mono font-medium">{initialDashboard.review_due_policies}</span></div>
              <div className="flex justify-between"><span>Unverified (manual)</span><span className="font-mono font-medium">{initialDashboard.unverified_policies}</span></div>
              <div className="flex justify-between"><span>Conflicting sources</span><span className="font-mono font-medium">{initialDashboard.conflicting_policies}</span></div>
            </CardContent>
          </Card>
        </div>
      )}

      {visiblePolicies.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No policies in this view yet. Click <strong>Add policy</strong> to record your health, term life, or LIC policies.
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {visiblePolicies.map(p => (
            <PolicyCard key={p.id} p={p} />
          ))}
        </div>
      )}
    </div>
  );
}
