import { Landmark } from "lucide-react";
import { getServerApi } from "@/lib/api/server";
import type { Holding } from "@/lib/api";
import { NpsClient } from "./nps-client";

export const dynamic = "force-dynamic";

export default async function NpsPage() {
  const api = await getServerApi();
  let holdings: Holding[] = [];
  try {
    const all = await api.holdings.list();
    holdings = all.filter(h => h.holding_type === "nps");
  } catch {
    // API offline
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight flex items-center gap-2">
          <Landmark className="h-6 w-6" /> NPS
        </h1>
        <p className="text-muted-foreground text-sm">
          National Pension System — Protean (NSDL CRA) statement sync &amp; daily live NAVs via npsnav.in.
        </p>
      </div>
      <NpsClient initialHoldings={holdings} />
    </div>
  );
}
