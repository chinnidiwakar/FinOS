"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Trash2, UserPlus, ShieldCheck, ShieldAlert, Upload, Download, Check, X, RefreshCw } from "lucide-react";
import {
  api,
  type InsurancePolicyDetail,
  type PolicyDocument,
  type PolicyMemberCreate,
  type PolicyPremium,
  type PremiumReconcileResult,
} from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { formatINR, formatDate } from "@/lib/utils";

type DetailTab = "overview" | "coverage" | "premiums" | "members" | "documents" | "verification";

export function PolicyDetailClient({ policy }: { policy: InsurancePolicyDetail }) {
  const router = useRouter();
  const [tab, setTab] = useState<DetailTab>("overview");
  const [busy, setBusy] = useState(false);

  const [memberName, setMemberName] = useState("");
  const [relationship, setRelationship] = useState<PolicyMemberCreate["relationship"]>("self");
  const [memberCover, setMemberCover] = useState("");

  const [premiums, setPremiums] = useState<PolicyPremium[]>([]);
  const [reconcileInfo, setReconcileInfo] = useState<PremiumReconcileResult | null>(null);
  const [premDueDate, setPremDueDate] = useState(policy.next_premium_date ?? "");
  const [premAmount, setPremAmount] = useState(policy.premium_amount ?? "");

  const [documents, setDocuments] = useState<PolicyDocument[]>([]);
  const [docType, setDocType] = useState("policy_schedule");
  const [docFile, setDocFile] = useState<File | null>(null);
  const [verificationEvents, setVerificationEvents] = useState(policy.verification_events);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setVerificationEvents(policy.verification_events);
  }, [policy.verification_events]);

  useEffect(() => {
    let active = true;
    setErrorMsg(null);
    if (tab === "premiums") {
      api.insurance.listPremiums(policy.id).then(rows => { if (active) setPremiums(rows); }).catch(err => {
        if (active) setErrorMsg(err instanceof Error ? err.message : "Failed to load premiums");
      });
    } else if (tab === "documents") {
      api.insurance.listDocuments(policy.id).then(rows => { if (active) setDocuments(rows); }).catch(err => {
        if (active) setErrorMsg(err instanceof Error ? err.message : "Failed to load documents");
      });
    }
    return () => { active = false; };
  }, [tab, policy.id]);

  async function handleAddMember(e: React.FormEvent) {
    e.preventDefault();
    if (!memberName.trim()) return;
    setBusy(true);
    try {
      await api.insurance.addMember(policy.id, {
        person_name: memberName.trim(),
        relationship,
        individual_sum_insured: memberCover || null,
      });
      setMemberName("");
      setMemberCover("");
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  async function handleRemoveMember(memberId: string) {
    setBusy(true);
    try {
      await api.insurance.removeMember(policy.id, memberId);
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  async function handleDeletePolicy() {
    setBusy(true);
    try {
      await api.insurance.deletePolicy(policy.id);
      router.push("/insurance");
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <Link href="/insurance" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground mb-2">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Insurance &amp; Policies
          </Link>
          <h1 className="font-display text-xl font-semibold tracking-tight">{policy.policy_name}</h1>
          <p className="text-sm text-muted-foreground">
            {policy.provider} · {policy.policy_type}
            {policy.policy_number_masked ? ` · ${policy.policy_number_masked}` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="outline" className="uppercase">{policy.policy_status}</Badge>
          <Badge variant={policy.verification_status === "verified" ? "default" : "secondary"}>
            {policy.verification_status === "verified"
              ? <><ShieldCheck className="h-3 w-3 mr-1" /> Verified</>
              : <><ShieldAlert className="h-3 w-3 mr-1" /> {policy.verification_status.replace("_", " ")}</>}
          </Badge>
          <Button variant="ghost" size="sm" onClick={handleDeletePolicy} disabled={busy} className="text-destructive">
            <Trash2 className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <div className="flex gap-1.5 flex-wrap border-b pb-2">
        {([
          { key: "overview", label: "Overview" },
          { key: "coverage", label: "Coverage / Benefits" },
          { key: "premiums", label: "Premium History" },
          { key: "members", label: `Insured Members (${policy.members.length})` },
          { key: "documents", label: "Documents" },
          { key: "verification", label: `Verification History (${policy.verification_events.length})` },
        ] as { key: DetailTab; label: string }[]).map(t => (
          <button
            key={t.key}
            onClick={() => { setTab(t.key); setStatusMsg(null); setErrorMsg(null); }}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
              tab === t.key ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground hover:bg-accent"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {errorMsg && (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div className="rounded-md border bg-muted/50 px-3 py-2 text-xs text-foreground">
          {statusMsg}
        </div>
      )}

      {tab === "overview" && (
        <Card>
          <CardHeader><CardTitle className="text-base">Policy Overview</CardTitle></CardHeader>
          <CardContent className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-sm">
            <div><span className="text-xs text-muted-foreground block">Policy Status</span><span className="font-medium capitalize">{policy.policy_status}</span></div>
            <div><span className="text-xs text-muted-foreground block">Owner</span><span className="font-medium">{policy.policy_owner}</span></div>
            <div><span className="text-xs text-muted-foreground block">Sum Assured</span><span className="font-mono font-semibold">{policy.sum_assured ? formatINR(parseFloat(policy.sum_assured)) : "—"}</span></div>
            <div><span className="text-xs text-muted-foreground block">Premium</span><span className="font-mono font-medium">{policy.premium_amount ? `${formatINR(parseFloat(policy.premium_amount))} (${policy.premium_frequency})` : "—"}</span></div>
            <div><span className="text-xs text-muted-foreground block">Next Premium Due</span><span>{policy.next_premium_date ? formatDate(policy.next_premium_date) : "—"}</span></div>
            <div><span className="text-xs text-muted-foreground block">Last Verified</span><span>{policy.last_verified_at ? formatDate(policy.last_verified_at) : "Never (Manual)"}</span></div>
            <div><span className="text-xs text-muted-foreground block">Commencement</span><span>{policy.commencement_date ? formatDate(policy.commencement_date) : "—"}</span></div>
            <div><span className="text-xs text-muted-foreground block">Expiry</span><span>{policy.expiry_date ? formatDate(policy.expiry_date) : "—"}</span></div>
            <div><span className="text-xs text-muted-foreground block">Maturity</span><span>{policy.maturity_date ? formatDate(policy.maturity_date) : "—"}</span></div>
            {policy.notes && <div className="col-span-full pt-2 border-t text-xs text-muted-foreground">{policy.notes}</div>}
          </CardContent>
        </Card>
      )}

      {tab === "coverage" && (
        <Card>
          <CardHeader><CardTitle className="text-base">Coverage &amp; Plan Terms</CardTitle></CardHeader>
          <CardContent className="text-sm space-y-2">
            {policy.health_details ? (
              <div className="grid grid-cols-2 gap-3">
                <div><span className="text-xs text-muted-foreground block">Floater Sum Insured</span><span>{policy.health_details.floater_sum_insured ? formatINR(parseFloat(policy.health_details.floater_sum_insured)) : "—"}</span></div>
                <div><span className="text-xs text-muted-foreground block">Room Rent Limit</span><span>{policy.health_details.room_rent_limit ?? "—"}</span></div>
                <div><span className="text-xs text-muted-foreground block">Restoration Benefit</span><span>{policy.health_details.restoration_benefit ?? "—"}</span></div>
                <div><span className="text-xs text-muted-foreground block">PED Waiting Period</span><span>{policy.health_details.pre_existing_disease_waiting_period ?? "—"}</span></div>
              </div>
            ) : policy.life_details ? (
              <div className="grid grid-cols-2 gap-3">
                <div><span className="text-xs text-muted-foreground block">Plan Name / Number</span><span>{[policy.life_details.plan_name, policy.life_details.plan_number].filter(Boolean).join(" · ") || "—"}</span></div>
                <div><span className="text-xs text-muted-foreground block">Term / PPT</span><span>{policy.life_details.policy_term_years ?? "—"} yrs / {policy.life_details.premium_paying_term_years ?? "—"} yrs</span></div>
                <div><span className="text-xs text-muted-foreground block">Vested Bonus (Declared)</span><span>{policy.life_details.vested_bonus ? formatINR(parseFloat(policy.life_details.vested_bonus)) : "Not available"}</span></div>
                <div><span className="text-xs text-muted-foreground block">Surrender Value</span><span>{policy.life_details.surrender_value ? formatINR(parseFloat(policy.life_details.surrender_value)) : "Not available"}</span></div>
                <div><span className="text-xs text-muted-foreground block">Nominee</span><span>{policy.life_details.nominee_information ?? "Not confirmed"}</span></div>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">No additional category-specific terms recorded yet.</p>
            )}
          </CardContent>
        </Card>
      )}

      {tab === "members" && (
        <Card>
          <CardHeader><CardTitle className="text-base">Insured Members</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={handleAddMember} className="flex flex-wrap items-end gap-2">
              <div>
                <label className="text-[10px] uppercase text-muted-foreground block">Member Name</label>
                <Input className="h-9 w-44" value={memberName} onChange={e => setMemberName(e.target.value)} placeholder="Name" />
              </div>
              <div>
                <label className="text-[10px] uppercase text-muted-foreground block">Relationship</label>
                <Select value={relationship} onValueChange={(v) => setRelationship(v as PolicyMemberCreate["relationship"])}>
                  <SelectTrigger className="h-9 w-32"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="self">Self</SelectItem>
                    <SelectItem value="spouse">Spouse</SelectItem>
                    <SelectItem value="child">Child</SelectItem>
                    <SelectItem value="parent">Parent</SelectItem>
                    <SelectItem value="other">Other</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <label className="text-[10px] uppercase text-muted-foreground block">Individual Cover (₹)</label>
                <Input className="h-9 w-36" type="number" value={memberCover} onChange={e => setMemberCover(e.target.value)} placeholder="Optional" />
              </div>
              <Button type="submit" size="sm" disabled={busy}><UserPlus className="h-3.5 w-3.5 mr-1" /> Add</Button>
            </form>

            {policy.members.length === 0 ? (
              <p className="text-xs text-muted-foreground">No insured members added yet.</p>
            ) : (
              <div className="divide-y">
                {policy.members.map(m => (
                  <div key={m.id} className="flex items-center justify-between py-2 text-sm">
                    <div>
                      <span className="font-medium">{m.person_name}</span>
                      <span className="text-xs text-muted-foreground ml-2 capitalize">({m.relationship})</span>
                    </div>
                    <div className="flex items-center gap-3">
                      {m.individual_sum_insured && (
                        <span className="font-mono text-xs">{formatINR(parseFloat(String(m.individual_sum_insured)))}</span>
                      )}
                      <Button variant="ghost" size="sm" onClick={() => handleRemoveMember(m.id)} disabled={busy}>
                        <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {tab === "verification" && (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Field Provenance</CardTitle>
              <p className="text-xs text-muted-foreground">
                Manual form entries remain Unverified until backed by an uploaded policy document, insurer email, or authorized API. More corroborating sources increase confidence.
              </p>
            </CardHeader>
            <CardContent>
              {(!policy.consolidated_provenance || policy.consolidated_provenance.length === 0) && policy.data_sources.length === 0 ? (
                <p className="text-xs text-muted-foreground">No provenance sources recorded.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b text-[10px] uppercase text-muted-foreground">
                        <th className="pb-2 pr-3">Field</th>
                        <th className="pb-2 pr-3">Value</th>
                        <th className="pb-2 pr-3">Evidence Sources</th>
                        <th className="pb-2 pr-3">Confidence</th>
                        <th className="pb-2">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(policy.consolidated_provenance ?? []).map(c => (
                        <tr key={c.field_name} className="border-b last:border-0">
                          <td className="py-2 pr-3 font-mono">{c.field_name}</td>
                          <td className="py-2 pr-3">{c.current_value ?? "—"}</td>
                          <td className="py-2 pr-3 text-muted-foreground">
                            {c.source_count > 0
                              ? `${c.source_count} source${c.source_count > 1 ? "s" : ""} (${c.sources.map(s => s.source_type.replace("_", " ")).join(", ")})`
                              : "Self-entered only (0 docs/emails)"}
                          </td>
                          <td className="py-2 pr-3">{Math.round(Number(c.confidence_score) * 100)}%</td>
                          <td className="py-2">
                            <Badge variant={c.verification_status === "verified" ? "default" : "secondary"} className="text-[10px]">
                              {c.verification_status === "verified" ? "verified" : "unverified"}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Verification Audit Trail</CardTitle></CardHeader>
            <CardContent className="divide-y text-xs">
              {verificationEvents.map(ev => (
                <div key={ev.id} className="py-2 flex items-center justify-between gap-2">
                  <div>
                    <span className="font-medium">{ev.event_type}</span> · <span className="font-mono">{ev.field_name}</span>
                    {ev.proposed_value && <span className="text-muted-foreground"> → {ev.proposed_value}</span>}
                    <Badge variant="outline" className="ml-2 text-[10px]">{ev.verification_status}</Badge>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {!ev.confirmed_at && ev.source_type !== "manual_entry" && (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            setErrorMsg(null);
                            setStatusMsg(null);
                            try {
                              const updated = await api.insurance.confirmVerification(ev.id);
                              setVerificationEvents(prev => prev.map(item => (item.id === updated.id ? updated : item)));
                              setStatusMsg(`Confirmed ${ev.field_name}`);
                              router.refresh();
                            } catch (err) {
                              setErrorMsg(err instanceof Error ? err.message : "Failed to confirm verification");
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          <Check className="h-3 w-3 mr-1" /> Confirm
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            setErrorMsg(null);
                            setStatusMsg(null);
                            try {
                              const updated = await api.insurance.rejectVerification(ev.id);
                              setVerificationEvents(prev => prev.map(item => (item.id === updated.id ? updated : item)));
                              setStatusMsg(`Rejected ${ev.field_name}`);
                              router.refresh();
                            } catch (err) {
                              setErrorMsg(err instanceof Error ? err.message : "Failed to reject verification");
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          <X className="h-3 w-3 mr-1" /> Reject
                        </Button>
                      </>
                    )}
                    <span className="text-muted-foreground whitespace-nowrap">{formatDate(ev.detected_at)}</span>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}

      {tab === "premiums" && (
        <div className="space-y-4">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-sm font-medium">Premium Schedule &amp; Payments</CardTitle>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    setErrorMsg(null);
                    setStatusMsg(null);
                    try {
                      const created = await api.insurance.generatePremiums(policy.id, 365);
                      setPremiums(await api.insurance.listPremiums(policy.id));
                      if (created.length > 0) {
                        setStatusMsg(`Generated ${created.length} premium occurrence(s) and synced to Bills.`);
                      } else if (!policy.premium_amount || !policy.next_premium_date) {
                        setStatusMsg("Set Premium Amount and Next Premium Date on the policy first.");
                      } else if (policy.policy_status !== "active") {
                        setStatusMsg(`Policy status is '${policy.policy_status}' — only active policies generate schedules.`);
                      } else {
                        setStatusMsg("All upcoming premium occurrences are already generated.");
                      }
                      router.refresh();
                    } catch (err) {
                      setErrorMsg(err instanceof Error ? err.message : "Failed to generate schedule");
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <RefreshCw className="h-3.5 w-3.5 mr-1" /> Generate Schedule
                </Button>
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    setErrorMsg(null);
                    setStatusMsg(null);
                    try {
                      const res = await api.insurance.reconcilePremiums(policy.id);
                      setReconcileInfo(res);
                      setPremiums(await api.insurance.listPremiums(policy.id));
                      setStatusMsg(
                        `Auto-reconciled ${res.auto_reconciled.length} premium(s), ${res.suggestions.length} suggestion(s) found.`
                      );
                      router.refresh();
                    } catch (err) {
                      setErrorMsg(err instanceof Error ? err.message : "Failed to auto-reconcile");
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Auto-Reconcile
                </Button>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <form
                onSubmit={async e => {
                  e.preventDefault();
                  if (!premDueDate || !premAmount) return;
                  setBusy(true);
                  try {
                    await api.insurance.addPremium(policy.id, {
                      due_date: premDueDate,
                      expected_amount: premAmount,
                      payment_status: "upcoming",
                    });
                    setPremiums(await api.insurance.listPremiums(policy.id));
                    router.refresh();
                  } finally {
                    setBusy(false);
                  }
                }}
                className="flex flex-wrap gap-2 items-center"
              >
                <Input type="date" value={premDueDate} onChange={e => setPremDueDate(e.target.value)} className="w-40" />
                <Input
                  type="number"
                  step="0.01"
                  placeholder="Amount (INR)"
                  value={premAmount}
                  onChange={e => setPremAmount(e.target.value)}
                  className="w-40"
                />
                <Button type="submit" size="sm" variant="secondary" disabled={busy}>Add Occurrence</Button>
              </form>

              {reconcileInfo && reconcileInfo.suggestions.length > 0 && (
                <div className="rounded-md border p-3 text-xs space-y-2 bg-muted/40">
                  <div className="font-medium">Suggested Transaction Matches (Confirm to Link)</div>
                  {reconcileInfo.suggestions.map(s => (
                    <div key={`${s.premium_id}-${s.transaction_id}`} className="flex items-center justify-between gap-2">
                      <span>{formatDate(s.txn_date)} · {s.txn_description} ({formatINR(Number(s.txn_amount))}) — {s.reason}</span>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            await api.insurance.updatePremium(s.premium_id, {
                              payment_status: "paid",
                              actual_amount: s.txn_amount,
                              paid_date: s.txn_date,
                            });
                            setReconcileInfo(null);
                            setPremiums(await api.insurance.listPremiums(policy.id));
                            router.refresh();
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        Confirm Match
                      </Button>
                    </div>
                  ))}
                </div>
              )}

              <div className="divide-y text-xs">
                {premiums.length === 0 && (
                  <p className="py-3 text-muted-foreground">No premium occurrences yet. Click Generate Schedule to create upcoming bills.</p>
                )}
                {premiums.map(p => (
                  <div key={p.id} className="py-2 flex items-center justify-between gap-2">
                    <div>
                      <span className="font-medium">{formatDate(p.due_date)}</span> · {formatINR(Number(p.expected_amount))}
                      {p.paid_date && <span className="text-muted-foreground"> · Paid {formatDate(p.paid_date)}</span>}
                      {p.bill_id && <Badge variant="outline" className="ml-2 text-[10px]">Bill Synced</Badge>}
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge variant={p.payment_status === "paid" ? "default" : "secondary"}>{p.payment_status}</Badge>
                      {p.payment_status !== "paid" && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              await api.insurance.updatePremium(p.id, { payment_status: "paid" });
                              setPremiums(await api.insurance.listPremiums(policy.id));
                              router.refresh();
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          Mark Paid
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {tab === "documents" && (
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Policy Documents (Private Storage)</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              <form
                onSubmit={async e => {
                  e.preventDefault();
                  if (!docFile) return;
                  setBusy(true);
                  setErrorMsg(null);
                  setStatusMsg(null);
                  try {
                    await api.insurance.uploadDocument(policy.id, docFile, docType);
                    setDocFile(null);
                    setDocuments(await api.insurance.listDocuments(policy.id));
                    setStatusMsg("Document uploaded privately.");
                    router.refresh();
                  } catch (err) {
                    setErrorMsg(err instanceof Error ? err.message : "Failed to upload document");
                  } finally {
                    setBusy(false);
                  }
                }}
                className="flex flex-wrap gap-2 items-center"
              >
                <Select value={docType} onValueChange={setDocType}>
                  <SelectTrigger className="w-44"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="policy_schedule">Policy Schedule</SelectItem>
                    <SelectItem value="policy_bond">Policy Bond</SelectItem>
                    <SelectItem value="premium_receipt">Premium Receipt</SelectItem>
                    <SelectItem value="renewal_notice">Renewal Notice</SelectItem>
                    <SelectItem value="policy_wording">Policy Wording</SelectItem>
                    <SelectItem value="endorsement">Endorsement</SelectItem>
                    <SelectItem value="other">Other</SelectItem>
                  </SelectContent>
                </Select>
                <Input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" onChange={e => setDocFile(e.target.files?.[0] ?? null)} className="w-64" />
                <Button type="submit" size="sm" disabled={busy || !docFile}>
                  <Upload className="h-3.5 w-3.5 mr-1" /> Upload
                </Button>
              </form>

              <div className="divide-y text-xs">
                {documents.length === 0 && (
                  <p className="py-3 text-muted-foreground">No documents uploaded yet.</p>
                )}
                {documents.map(doc => (
                  <div key={doc.id} className="py-2 flex items-center justify-between gap-2 flex-wrap">
                    <div>
                      <span className="font-medium">{doc.document_name}</span>
                      <span className="text-muted-foreground"> · {doc.document_type.replace("_", " ")}</span>
                      {doc.file_size != null && <span className="text-muted-foreground"> · {(doc.file_size / 1024).toFixed(1)} KB</span>}
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          setErrorMsg(null);
                          setStatusMsg(null);
                          try {
                            const created = await api.insurance.attestDocument(policy.id, doc.id);
                            setStatusMsg(
                              created.length > 0
                                ? `Verified ${created.length} field(s) using ${doc.document_name}.`
                                : `${doc.document_name} is already linked to all populated fields.`
                            );
                            router.refresh();
                          } catch (err) {
                            setErrorMsg(err instanceof Error ? err.message : "Failed to link document evidence");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        <ShieldCheck className="h-3.5 w-3.5 mr-1" /> Verify Fields with Doc
                      </Button>
                      <a
                        href={api.insurance.documentDownloadUrl(doc.id)}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-primary hover:underline"
                      >
                        <Download className="h-3.5 w-3.5" /> Download
                      </a>
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
