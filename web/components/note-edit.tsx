"use client";

import { useState, useRef, useCallback } from "react";
import { StickyNote } from "lucide-react";
import { api } from "@/lib/api";
import { FloatingPanel } from "@/components/floating-panel";

interface Props {
  txnId: string;
  notes: string | null;
  /** When true, renders an always-visible inline editor instead of an icon trigger. */
  inline?: boolean;
  /** Called after a successful save with the new value. */
  onChange?: (note: string | null) => void;
}

export function NoteEdit({ txnId, notes, inline = false, onChange }: Props) {
  const [committed, setCommitted] = useState<string | null>(notes);
  const [draft, setDraft]         = useState(notes ?? "");
  const [open, setOpen]           = useState(false);
  const [saving, setSaving]       = useState(false);
  const [saved, setSaved]         = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const openPanel = useCallback(() => {
    setDraft(committed ?? "");
    setOpen(true);
    setTimeout(() => textareaRef.current?.focus(), 10);
  }, [committed]);

  async function save() {
    const trimmed = draft.trim();
    setSaving(true);
    if (!inline) setOpen(false);
    try {
      await api.transactions.updateNotes(txnId, trimmed || null);
      setCommitted(trimmed || null);
      onChange?.(trimmed || null);
      if (inline) { setSaved(true); setTimeout(() => setSaved(false), 1500); }
    } finally {
      setSaving(false);
    }
  }

  // Inline mode: always-visible textarea + save button (used in expanded detail panel)
  if (inline) {
    return (
      <div className="space-y-2">
        <textarea
          value={draft}
          onChange={e => { setDraft(e.target.value); setSaved(false); }}
          onKeyDown={e => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) save(); }}
          placeholder="Why was this payment made?"
          rows={3}
          className="w-full resize-none rounded-md border px-3 py-2 text-sm outline-none bg-transparent placeholder:text-muted-foreground focus:ring-1 focus:ring-primary"
          disabled={saving}
        />
        <div className="flex justify-end gap-3">
          <button
            onClick={save}
            disabled={saving || draft.trim() === (committed ?? "")}
            className="text-sm font-medium text-primary hover:opacity-80 disabled:opacity-40 transition-opacity"
          >
            {saving ? "Saving…" : saved ? "Saved ✓" : "Save"}
          </button>
        </div>
      </div>
    );
  }

  // Default mode: sticky-note icon trigger + floating panel
  return (
    <>
      <button
        ref={triggerRef}
        onClick={openPanel}
        disabled={saving}
        className="group flex items-center gap-1 shrink-0"
        title={committed ?? "Add a note"}
      >
        {committed ? (
          <StickyNote className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
        ) : (
          <StickyNote className="h-3.5 w-3.5 text-muted-foreground opacity-30 group-hover:opacity-70 transition-opacity" />
        )}
      </button>
      <FloatingPanel
        open={open}
        onOpenChange={setOpen}
        anchorRef={triggerRef}
        panelId={`note-panel-${txnId}`}
        title="Note"
        width={260}
        estimatedHeight={140}
        className="p-2 space-y-2"
      >
        <textarea
          ref={textareaRef}
          value={draft}
          onChange={e => setDraft(e.target.value)}
          onKeyDown={e => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) save();
          }}
          placeholder="Why was this payment made?"
          rows={3}
          className="w-full resize-none rounded-md border px-2 py-1.5 text-sm sm:text-xs outline-none bg-transparent placeholder:text-muted-foreground"
        />
        <div className="flex justify-end gap-3 sm:gap-2">
          <button onClick={() => setOpen(false)} className="text-sm sm:text-xs text-muted-foreground hover:text-foreground">
            Cancel
          </button>
          <button onClick={save} className="text-sm sm:text-xs font-medium text-primary hover:opacity-80">
            Save
          </button>
        </div>
      </FloatingPanel>
    </>
  );
}
