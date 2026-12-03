import { Coins } from "lucide-react";
import { getServerApi } from "@/lib/api/server";
import type { Holding } from "@/lib/api";
import { GoldClient } from "./gold-client";

export const dynamic = "force-dynamic";

export default async function GoldPage() {
  const api = await getServerApi();
  let holdings: Holding[] = [];
  let rates = null;

  try {
    const [all, liveRates] = await Promise.all([
      api.holdings.list(),
      api.holdings.metalsRates().catch(() => null),
    ]);
    holdings = all.filter(h => h.holding_type === "gold");
    rates = liveRates;
  } catch {
    // API offline
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight flex items-center gap-2">
          <Coins className="h-6 w-6" /> Gold &amp; Silver
        </h1>
        <p className="text-muted-foreground text-sm">
          Digital Gold/Silver (Paytm MMTC-PAMP, SafeGold, Gullak), SGBs, and physical bullion — with live pricing &amp; P&amp;L.
        </p>
      </div>
      <GoldClient initialHoldings={holdings} initialRates={rates} />
    </div>
  );
}
