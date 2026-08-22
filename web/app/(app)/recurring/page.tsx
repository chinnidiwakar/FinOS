import { Repeat } from "lucide-react";
import { getServerApi } from "@/lib/api/server";
import type { RecurringList } from "@/lib/api";
import { RecurringClient } from "./recurring-client";
import { ApiOfflineNotice } from "@/components/api-offline-notice";

export const dynamic = "force-dynamic";

export default async function RecurringPage() {
  const api = await getServerApi();
  let data: RecurringList = { active: [], candidates: [] };
  try {
    data = await api.recurring.list();
  } catch {
    return <ApiOfflineNotice />;
  }

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="font-display text-xl font-semibold tracking-tight flex items-center gap-2">
          <Repeat className="h-5 w-5" /> Recurring
        </h1>
        <p className="text-sm text-muted-foreground">
          Detected subscriptions, bills, SIPs and mandates. Confident series are
          tracked automatically; uncertain ones wait for your review.
        </p>
      </div>
      <RecurringClient initial={data} />
    </div>
  );
}
