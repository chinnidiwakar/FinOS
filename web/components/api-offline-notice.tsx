/**
 * Shared "could not reach the API" fallback. The `make dev-api` hint only
 * makes sense to someone running this locally — it was shipping to prod
 * users verbatim, who have no Makefile to run.
 */
export function ApiOfflineNotice() {
  return (
    <div className="flex flex-col items-center justify-center h-64 gap-3 text-muted-foreground">
      <p className="text-sm">Could not reach the API. Is the server running?</p>
      {process.env.NODE_ENV === "development" && (
        <p className="text-xs font-mono">make dev-api</p>
      )}
    </div>
  );
}
