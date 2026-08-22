"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Trash2, Play, Pencil, Sparkles, Check, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { ScrollHint } from "@/components/ui/scroll-hint";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { api, type CategoryRule, type CategoryRuleWritable } from "@/lib/api";

const SOURCE_LABELS: Record<CategoryRule["source"], string> = {
  seed:    "Built-in",
  user:    "Yours",
  learned: "Learned",
};

interface Props {
  initialRules: CategoryRule[];
  categories: string[];
}

const PATTERN_TYPE_LABELS: Record<string, string> = {
  contains: "Contains",
  exact:    "Exact",
  regex:    "Regex",
};

function RuleForm({
  initial,
  categories,
  onSave,
  onCancel,
}: {
  initial?: Partial<CategoryRule>;
  categories: string[];
  onSave: (data: CategoryRuleWritable) => Promise<void>;
  onCancel: () => void;
}) {
  const [form, setForm] = useState({
    pattern:       initial?.pattern ?? "",
    pattern_type:  initial?.pattern_type ?? "contains",
    category:      initial?.category ?? categories[0] ?? "",
    subcategory:   initial?.subcategory ?? "",
    merchant_clean: initial?.merchant_clean ?? "",
    priority:      initial?.priority ?? 50,
    is_active:     initial?.is_active ?? true,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      await onSave({
        ...form,
        merchant_clean: form.merchant_clean || null,
        subcategory:    form.subcategory || null,
      } as CategoryRuleWritable);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4 mt-2">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div className="space-y-1.5 sm:col-span-2">
          <Label>Pattern</Label>
          <Input
            placeholder="e.g. SWIGGY or UPI.*SWIGGY"
            value={form.pattern}
            onChange={(e) => setForm((f) => ({ ...f, pattern: e.target.value }))}
            required
          />
        </div>

        <div className="space-y-1.5">
          <Label>Match type</Label>
          <Select value={form.pattern_type} onValueChange={(v) => setForm((f) => ({ ...f, pattern_type: v as "contains" | "exact" | "regex" }))}>
            <SelectTrigger><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="contains">Contains</SelectItem>
              <SelectItem value="exact">Exact match</SelectItem>
              <SelectItem value="regex">Regex</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5">
          <Label>Priority <span className="text-muted-foreground">(higher = first)</span></Label>
          <Input
            type="number"
            min={0} max={200}
            value={form.priority}
            onChange={(e) => setForm((f) => ({ ...f, priority: Number(e.target.value) }))}
          />
        </div>

        <div className="space-y-1.5 sm:col-span-2">
          <Label>Category</Label>
          <Select value={form.category} onValueChange={(v) => setForm((f) => ({ ...f, category: v }))}>
            <SelectTrigger><SelectValue /></SelectTrigger>
            <SelectContent>
              {categories.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5">
          <Label>Subcategory <span className="text-muted-foreground">(optional)</span></Label>
          <Input
            placeholder="e.g. OTT, Pharmacy"
            value={form.subcategory}
            onChange={(e) => setForm((f) => ({ ...f, subcategory: e.target.value }))}
          />
        </div>

        <div className="space-y-1.5">
          <Label>Merchant filter <span className="text-muted-foreground">(optional)</span></Label>
          <Input
            placeholder="Only match this merchant"
            value={form.merchant_clean}
            onChange={(e) => setForm((f) => ({ ...f, merchant_clean: e.target.value }))}
          />
        </div>
      </div>

      {error && <p className="text-sm text-destructive">{error}</p>}

      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
        <Button type="submit" disabled={loading}>{loading ? "Saving..." : "Save Rule"}</Button>
      </div>
    </form>
  );
}


export function RulesClient({ initialRules, categories }: Props) {
  const router = useRouter();
  const [rules, setRules] = useState<CategoryRule[]>(initialRules);
  const [addOpen, setAddOpen] = useState(false);
  const [editRule, setEditRule] = useState<CategoryRule | null>(null);
  const [applying, setApplying] = useState(false);
  const [applyMsg, setApplyMsg] = useState<string | null>(null);

  async function handleAdd(data: CategoryRuleWritable) {
    const rule = await api.categories.createRule(data);
    setRules((r) => [rule, ...r].sort((a, b) => b.priority - a.priority));
    setAddOpen(false);
  }

  async function handleEdit(data: CategoryRuleWritable) {
    if (!editRule) return;
    const updated = await api.categories.updateRule(editRule.id, data);
    setRules((r) => r.map((x) => (x.id === updated.id ? updated : x)).sort((a, b) => b.priority - a.priority));
    setEditRule(null);
  }

  async function handleDelete(id: string) {
    await api.categories.deleteRule(id);
    setRules((r) => r.filter((x) => x.id !== id));
  }

  async function handleToggle(rule: CategoryRule) {
    const updated = await api.categories.updateRule(rule.id, { is_active: !rule.is_active });
    setRules((r) => r.map((x) => (x.id === updated.id ? updated : x)));
  }

  // Rules Step 2 (rule_learning.py) created from repeated corrections but
  // couldn't confirm on its own (a single correction, or disagreeing ones) —
  // surfaced here for a one-click decision instead of auto-applying.
  const suggestions = rules.filter((r) => r.source === "learned" && !r.is_active);
  const visibleRules = rules.filter((r) => !(r.source === "learned" && !r.is_active));

  async function handleApprove(rule: CategoryRule) {
    const updated = await api.categories.updateRule(rule.id, { is_active: true });
    setRules((r) => r.map((x) => (x.id === updated.id ? updated : x)));
  }

  async function handleApply(useLlm: boolean) {
    setApplying(true);
    setApplyMsg(null);
    let totalRules = 0, totalLlm = 0, passes = 0;
    try {
      // Loop until nothing is left to categorize (handles batch size limits)
      while (true) {
        const result = await api.categories.apply(useLlm);
        totalRules += result.rules_applied;
        totalLlm  += result.llm_applied;
        passes++;

        if (result.llm_skipped_reason) {
          setApplyMsg(`Rules: ${totalRules} updated. ⚠ LLM skipped: ${result.llm_skipped_reason}`);
          break;
        }
        // Stop when this pass did nothing (no more to categorize)
        if (result.total_updated === 0) break;
        // Safety cap — never more than 20 passes
        if (passes >= 20) break;

        setApplyMsg(`Pass ${passes}: ${totalRules} via rules, ${totalLlm} via LLM so far…`);
      }

      const total = totalRules + totalLlm;
      setApplyMsg(
        total === 0
          ? "All transactions already categorized — nothing to do."
          : `Done in ${passes} pass${passes > 1 ? "es" : ""}: ${totalRules} via rules, ${totalLlm} via LLM — ${total} total updated.`
      );
      router.refresh();
    } catch (err) {
      setApplyMsg(err instanceof Error ? err.message : "Apply failed");
    } finally {
      setApplying(false);
    }
  }

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <Dialog open={addOpen} onOpenChange={setAddOpen}>
          <DialogTrigger asChild>
            <Button size="sm"><Plus className="h-4 w-4" />Add Rule</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader><DialogTitle>New Category Rule</DialogTitle></DialogHeader>
            <RuleForm categories={categories} onSave={handleAdd} onCancel={() => setAddOpen(false)} />
          </DialogContent>
        </Dialog>

        <Button size="sm" variant="outline" onClick={() => handleApply(false)} disabled={applying}>
          <Play className="h-4 w-4" />
          {applying ? "Applying..." : "Apply Rules"}
        </Button>
        <Button size="sm" variant="outline" onClick={() => handleApply(true)} disabled={applying}>
          <Play className="h-4 w-4" />
          {applying ? "Applying..." : "Apply Rules + LLM"}
        </Button>

        {applyMsg && (
          <p className="text-sm text-muted-foreground">{applyMsg}</p>
        )}
      </div>

      {/* Edit dialog */}
      <Dialog open={!!editRule} onOpenChange={(o) => !o && setEditRule(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>Edit Rule</DialogTitle></DialogHeader>
          {editRule && (
            <RuleForm
              initial={editRule}
              categories={categories}
              onSave={handleEdit}
              onCancel={() => setEditRule(null)}
            />
          )}
        </DialogContent>
      </Dialog>

      {/* Suggested rules — learned from repeated corrections, not confident enough to auto-apply */}
      {suggestions.length > 0 && (
        <Card className="border-primary/30">
          <CardContent className="p-4 space-y-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-primary" />
              <h2 className="text-sm font-medium">Suggested rules from your corrections</h2>
            </div>
            <div className="space-y-2">
              {suggestions.map((rule) => (
                <div key={rule.id} className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm">
                  <div className="min-w-0">
                    <span className="font-mono text-xs truncate">{rule.pattern}</span>
                    <span className="text-muted-foreground"> → {rule.category}</span>
                    {rule.subcategory && <span className="text-xs text-muted-foreground"> · {rule.subcategory}</span>}
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <Button size="icon" variant="ghost" className="h-7 w-7 text-primary hover:text-primary" onClick={() => handleApprove(rule)} title="Approve">
                      <Check className="h-3.5 w-3.5" />
                    </Button>
                    <Button size="icon" variant="ghost" className="h-7 w-7 text-destructive hover:text-destructive" onClick={() => handleDelete(rule.id)} title="Dismiss">
                      <X className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Rules table */}
      <Card>
        <CardContent className="p-0">
          {visibleRules.length === 0 ? (
            <p className="text-sm text-muted-foreground py-12 text-center">
              No rules yet.{" "}
              <button className="underline text-primary" onClick={() => setAddOpen(true)}>Add the first one</button>.
            </p>
          ) : (
            <>
            <ScrollHint />
            <div className="overflow-x-auto"><table className="w-full text-sm min-w-[560px]">
              <thead>
                <tr className="border-b bg-muted/40">
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground">Pattern</th>
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground">Type</th>
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground">Category</th>
                  <th className="px-4 py-3 text-left font-medium text-muted-foreground">Source</th>
                  <th className="px-4 py-3 text-center font-medium text-muted-foreground">Priority</th>
                  <th className="px-4 py-3 text-center font-medium text-muted-foreground">Hits</th>
                  <th className="px-4 py-3 text-center font-medium text-muted-foreground">Active</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {visibleRules.map((rule) => (
                  <tr key={rule.id} className={`border-b last:border-0 hover:bg-muted/20 ${!rule.is_active ? "opacity-50" : ""}`}>
                    <td className="px-4 py-2.5 font-mono text-xs max-w-xs truncate">{rule.pattern}</td>
                    <td className="px-4 py-2.5">
                      <Badge variant="outline" className="text-xs font-mono">
                        {PATTERN_TYPE_LABELS[rule.pattern_type]}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5">
                      <span className="text-sm">{rule.category}</span>
                      {rule.subcategory && (
                        <span className="text-xs text-muted-foreground ml-1">· {rule.subcategory}</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge variant="outline" className="text-xs">{SOURCE_LABELS[rule.source]}</Badge>
                    </td>
                    <td className="px-4 py-2.5 text-center text-muted-foreground">{rule.priority}</td>
                    <td className="px-4 py-2.5 text-center">
                      {rule.hit_count > 0 ? (
                        <span className="text-muted-foreground">{rule.hit_count}</span>
                      ) : (
                        <span className="text-xs text-amber-600 dark:text-amber-400" title="Never matched a transaction — check for a typo">
                          never matched
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-center">
                      <button
                        onClick={() => handleToggle(rule)}
                        className={`w-8 h-4 rounded-full transition-colors ${rule.is_active ? "bg-primary" : "bg-muted"}`}
                      />
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="flex justify-end gap-1">
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => setEditRule(rule)}>
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          size="icon" variant="ghost"
                          className="h-7 w-7 text-destructive hover:text-destructive"
                          onClick={() => handleDelete(rule.id)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
