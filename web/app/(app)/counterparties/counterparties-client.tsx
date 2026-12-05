"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { Counterparty } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Plus, Pencil, Trash2, Check, X } from "lucide-react";
import { formatINR } from "@/lib/utils";

export function CounterpartiesClient({ initial }: { initial: Counterparty[] }) {
  const router = useRouter();
  const [rows, setRows] = useState<Counterparty[]>(initial);
  const [newName, setNewName] = useState("");
  const [newRel, setNewRel] = useState("");
  const [busy, setBusy] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");

  const totalOwed = rows.reduce((s, r) => s + parseFloat(r.owed_to_you), 0);
  const totalHeld = rows.reduce((s, r) => s + parseFloat(r.held_by_you), 0);

  async function refresh() {
    setRows(await api.counterparties.list());
  }

  async function add() {
    if (!newName.trim()) return;
    setBusy(true);
    try {
      await api.counterparties.create({ name: newName.trim(), relationship: newRel.trim() || null });
      setNewName(""); setNewRel("");
      await refresh();
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  async function saveName(id: string) {
    if (!editName.trim()) return;
    setBusy(true);
    try {
      await api.counterparties.update(id, { name: editName.trim() });
      setEditingId(null);
      await refresh();
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    setBusy(true);
    try {
      await api.counterparties.remove(id);
      setRows(prev => prev.filter(r => r.id !== id));
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4">
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-muted-foreground">Owed to you</p>
            <p className="text-2xl font-bold text-green-600">{formatINR(totalOwed)}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-muted-foreground">You&apos;re holding for others</p>
            <p className="text-2xl font-bold text-amber-600">{formatINR(totalHeld)}</p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardContent className="p-4 space-y-3">
          <div className="flex flex-wrap items-end gap-2">
            <div className="flex-1 min-w-[160px]">
              <label className="text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">Name</label>
              <input
                value={newName}
                onChange={e => setNewName(e.target.value)}
                placeholder="Rahul, Sister…"
                className="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              />
            </div>
            <div className="flex-1 min-w-[120px]">
              <label className="text-[10px] font-semibold uppercase tracking-widest text-muted-foreground">Relationship (optional)</label>
              <input
                value={newRel}
                onChange={e => setNewRel(e.target.value)}
                placeholder="friend, family…"
                className="mt-1 w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              />
            </div>
            <button
              onClick={add}
              disabled={busy || !newName.trim()}
              className="inline-flex items-center gap-1 rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" /> Add
            </button>
          </div>

          {rows.length === 0 ? (
            <p className="text-sm text-muted-foreground py-6 text-center">
              No counterparties yet. Add one, then tag a transaction as “not my money”.
            </p>
          ) : (
            <div className="divide-y rounded-md border">
              {rows.map(r => (
                <div key={r.id} className="flex items-center justify-between gap-3 px-3 py-2.5">
                  <div className="min-w-0 flex items-center gap-2">
                    {editingId === r.id ? (
                      <>
                        <input
                          value={editName}
                          onChange={e => setEditName(e.target.value)}
                          onKeyDown={e => e.key === "Enter" && saveName(r.id)}
                          className="rounded border bg-background px-2 py-1 text-sm"
                          autoFocus
                        />
                        <button onClick={() => saveName(r.id)} disabled={busy} className="text-green-600"><Check className="h-4 w-4" /></button>
                        <button onClick={() => setEditingId(null)} className="text-muted-foreground"><X className="h-4 w-4" /></button>
                      </>
                    ) : (
                      <>
                        <span className="font-medium truncate">{r.name}</span>
                        {r.relationship && <span className="text-xs text-muted-foreground">· {r.relationship}</span>}
                      </>
                    )}
                  </div>
                  <div className="flex items-center gap-4 shrink-0">
                    {parseFloat(r.owed_to_you) !== 0 && (
                      <span className="text-sm text-green-600 tabular-nums">owes {formatINR(parseFloat(r.owed_to_you))}</span>
                    )}
                    {parseFloat(r.held_by_you) !== 0 && (
                      <span className="text-sm text-amber-600 tabular-nums">holding {formatINR(parseFloat(r.held_by_you))}</span>
                    )}
                    {parseFloat(r.owed_to_you) === 0 && parseFloat(r.held_by_you) === 0 && (
                      <span className="text-xs text-muted-foreground">settled</span>
                    )}
                    <button
                      onClick={() => { setEditingId(r.id); setEditName(r.name); }}
                      className="text-muted-foreground hover:text-foreground"
                      title="Rename"
                    ><Pencil className="h-3.5 w-3.5" /></button>
                    <button
                      onClick={() => remove(r.id)}
                      disabled={busy}
                      className="text-muted-foreground hover:text-destructive"
                      title="Delete (tags stay on transactions)"
                    ><Trash2 className="h-3.5 w-3.5" /></button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
