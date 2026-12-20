"use client";

import { useEffect, useRef, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, type ReconcileResult } from "@/lib/api";

type ReconcileJobState = {
  loading: boolean;
  progress: ReconcileResult | null;
  result: ReconcileResult | null;
  error: string | null;
  completedAt: number | null;
};

let jobState: ReconcileJobState = {
  loading: false,
  progress: null,
  result: null,
  error: null,
  completedAt: null,
};

const listeners = new Set<() => void>();
const completionListeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot() {
  return jobState;
}

function dismissReconcileStatus() {
  jobState = {
    ...jobState,
    result: null,
    error: null,
    completedAt: null,
  };
  emit();
}

async function runReconcileJob(days?: number) {
  if (jobState.loading) return;
  jobState = {
    loading: true,
    progress: null,
    result: null,
    error: null,
    completedAt: null,
  };
  emit();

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
      jobState = {
        ...jobState,
        progress: { ...agg },
      };
      emit();
      // Advance by every row the batch processed. Counting only
      // still_skipped+errors under-advanced past recovered rows and could
      // re-process them forever; a batch that processes nothing but still
      // reports remaining must also stop rather than spin.
      const advanced = res.recovered + res.still_skipped + res.errors;
      offset += advanced;
      hasMore = res.remaining > 0 && advanced > 0;
    }
    jobState = {
      loading: false,
      progress: null,
      result: agg,
      error: null,
      completedAt: Date.now(),
    };
    emit();
    for (const cb of completionListeners) cb();
  } catch (err) {
    jobState = {
      loading: false,
      progress: null,
      result: null,
      error: err instanceof Error ? err.message : "Reconcile failed",
      completedAt: Date.now(),
    };
    emit();
  }
}

/**
 * Re-runs this person's entire email ingest backlog (skipped/unresolved_account/
 * error) — useful after a parser fix ships, since Gmail already labels these
 * messages "processed" and the live poller never retries them on its own.
 *
 * State lives in a module-level store so navigating to another page does not
 * cancel the run or discard its results when the user returns.
 */
export function ReconcileButton({ label = "Reconcile", days }: { label?: string; days?: number } = {}) {
  const router = useRouter();
  const { loading, progress, result, error, completedAt } = useSyncExternalStore(
    subscribe,
    getSnapshot,
    getSnapshot
  );
  const refreshedForRef = useRef<number | null>(null);

  useEffect(() => {
    const onComplete = () => router.refresh();
    completionListeners.add(onComplete);
    return () => {
      completionListeners.delete(onComplete);
    };
  }, [router]);

  useEffect(() => {
    if (completedAt && result && refreshedForRef.current !== completedAt) {
      refreshedForRef.current = completedAt;
      router.refresh();
    }
  }, [completedAt, result, router]);

  return (
    <div className="flex flex-col items-end gap-1">
      <Button variant="outline" size="sm" onClick={() => void runReconcileJob(days)} disabled={loading}>
        <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        {loading
          ? `Reconciling…${progress ? ` (${progress.recovered} recovered${progress.remaining ? `, ${progress.remaining} left` : ""})` : ""}`
          : label}
      </Button>
      {result && (
        <div className="flex flex-col items-end gap-0.5 text-right">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <span>
              Recovered {result.recovered} ({result.sms_recovered} SMS), still skipped {result.still_skipped}
              {result.errors > 0 ? `, ${result.errors} error${result.errors === 1 ? "" : "s"}` : ""}
            </span>
            <button
              type="button"
              onClick={dismissReconcileStatus}
              className="text-muted-foreground hover:text-foreground"
              aria-label="Dismiss reconcile summary"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
          {result.errors > 0 && Array.isArray((result as { error_details?: string[] }).error_details) && (
            <ul className="text-[11px] text-destructive space-y-0.5 max-w-md">
              {(result as { error_details?: string[] }).error_details!.map((d, i) => (
                <li key={i} className="truncate" title={d}>{d}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {error && (
        <div className="flex items-center gap-1.5 text-xs text-destructive">
          <span>{error}</span>
          <button
            type="button"
            onClick={dismissReconcileStatus}
            className="text-destructive/80 hover:text-destructive"
            aria-label="Dismiss reconcile error"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      )}
    </div>
  );
}
