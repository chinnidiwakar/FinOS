import { Landmark } from "lucide-react";
import { InvestmentTypeSection } from "../investment-type-section";

export const dynamic = "force-dynamic";

export default function NpsPage() {
  return (
    <InvestmentTypeSection
      holdingType="nps"
      label="NPS"
      icon={Landmark}
      description="National Pension System accounts"
      syncHint='Ask Claude: "sync my NPS" to pull the current balance from IndMoney — or add/update one manually below.'
    />
  );
}
