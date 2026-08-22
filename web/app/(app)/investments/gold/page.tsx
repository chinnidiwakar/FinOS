import { Coins } from "lucide-react";
import { InvestmentTypeSection } from "../investment-type-section";

export const dynamic = "force-dynamic";

export default function GoldPage() {
  return (
    <InvestmentTypeSection
      holdingType="gold"
      label="Gold"
      icon={Coins}
      description="Physical gold, SGBs, and digital gold"
      syncHint='Set a quantity (grams) and purity when adding — it gets auto-priced daily from live gold rates, or refresh on demand via "Update Balance".'
    />
  );
}
