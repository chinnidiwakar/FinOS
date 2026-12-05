import { getServerApi } from "@/lib/api/server";
import { ApiOfflineNotice } from "@/components/api-offline-notice";
import type { Counterparty } from "@/lib/api";
import { CounterpartiesClient } from "./counterparties-client";

export const dynamic = "force-dynamic";

export default async function CounterpartiesPage() {
  const api = await getServerApi();
  let counterparties: Counterparty[] = [];
  try {
    counterparties = await api.counterparties.list();
  } catch {
    return <ApiOfflineNotice />;
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight">Counterparties</h1>
        <p className="text-muted-foreground text-sm">
          Money that isn&apos;t yours — who owes you, and what you&apos;re holding for others.
        </p>
      </div>
      <CounterpartiesClient initial={counterparties} />
    </div>
  );
}
