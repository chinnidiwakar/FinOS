import { Landmark } from "lucide-react";
import { InvestmentTypeSection } from "../investment-type-section";

export const dynamic = "force-dynamic";

export default function PpfPage() {
  return (
    <InvestmentTypeSection
      holdingType="ppf"
      label="PPF"
      icon={Landmark}
      description="Public Provident Fund accounts"
      syncHint='Ask Claude: "sync my PPF" to pull the current balance from IndMoney — or add/update one manually below.'
    />
  );
}
