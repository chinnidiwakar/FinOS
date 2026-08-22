"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, type ReconcileResult } from "@/lib/api";

/**
 * Re-runs this person's entire email ingest backlog (skipped/unresolved_account/
 * error) — useful after a parser fix ships, since Gmail already labels these
 * messages "processed" and the live poller never retries them on its own.
 */
export function ReconcileButton() {
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ReconcileResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleClick() {
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await api.ingest.reconcile();
      setResult(res);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reconcile failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <Button variant="outline" size="sm" onClick={handleClick} disabled={loading}>
        <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        {loading ? "Reconciling…" : "Reconcile"}
      </Button>
      {result && (
        <p className="text-xs text-muted-foreground">
          Recovered {result.recovered}, still skipped {result.still_skipped}
          {result.errors > 0 ? `, ${result.errors} error${result.errors === 1 ? "" : "s"}` : ""}
        </p>
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
