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
export function ReconcileButton({ label = "Reconcile", days }: { label?: string; days?: number } = {}) {
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [progress, setProgress] = useState<ReconcileResult | null>(null);
  const [result, setResult] = useState<ReconcileResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleClick() {
    setLoading(true);
    setError(null);
    setResult(null);
    setProgress(null);
    try {
      const details = new Set<string>();
      const agg: ReconcileResult & { error_details?: string[] } = {
        recovered: 0,
        still_skipped: 0,
        errors: 0,
        remaining: 0,
        sms_recovered: 0,
        sms_still_skipped: 0,
        sms_errors: 0,
        error_details: [],
      };
      let offset = 0;
      let hasMore = true;
      while (hasMore) {
        const res = await api.ingest.reconcile({ limit: 25, offset, days, include_sms: offset === 0 });
        agg.recovered += res.recovered;
        agg.still_skipped += res.still_skipped;
        agg.errors += res.errors;
        agg.sms_recovered += res.sms_recovered;
        if (offset === 0) {
          agg.sms_still_skipped = res.sms_still_skipped ?? 0;
          agg.sms_errors = res.sms_errors ?? 0;
        }
        agg.remaining = res.remaining;
        for (const d of (res as { error_details?: string[] }).error_details ?? []) {
          if (details.size < 5) details.add(d);
        }
        agg.error_details = Array.from(details);
        setProgress({ ...agg });
        // Advance by every row the batch processed. Counting only
        // still_skipped+errors under-advanced past recovered rows and could
        // re-process them forever; a batch that processes nothing but still
        // reports remaining must also stop rather than spin.
        const advanced = res.recovered + res.still_skipped + res.errors;
        offset += advanced;
        hasMore = res.remaining > 0 && advanced > 0;
      }
      setResult(agg);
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
        {loading
          ? `Reconciling…${progress ? ` (${progress.recovered} recovered)` : ""}`
          : label}
      </Button>
      {result && (
        <div className="flex flex-col items-end gap-0.5 text-right">
          <p className="text-xs text-muted-foreground">
            Recovered {result.recovered} ({result.sms_recovered} SMS), still skipped {result.still_skipped}
            {result.errors > 0 ? `, ${result.errors} error${result.errors === 1 ? "" : "s"}` : ""}
          </p>
          {result.errors > 0 && Array.isArray((result as { error_details?: string[] }).error_details) && (
            <ul className="text-[11px] text-destructive space-y-0.5 max-w-md">
              {(result as { error_details?: string[] }).error_details!.map((d, i) => (
                <li key={i} className="truncate" title={d}>{d}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
