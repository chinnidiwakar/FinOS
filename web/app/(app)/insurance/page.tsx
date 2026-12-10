import { getServerApi } from "@/lib/api/server";
import type { InsuranceDashboard, InsurancePolicy } from "@/lib/api";
import { ApiOfflineNotice } from "@/components/api-offline-notice";
import { InsuranceClient } from "./insurance-client";

export const dynamic = "force-dynamic";

export default async function InsurancePage() {
  const api = await getServerApi();
  let dashboard: InsuranceDashboard;
  let policies: InsurancePolicy[];
  try {
    [dashboard, policies] = await Promise.all([
      api.insurance.dashboard(),
      api.insurance.listPolicies(),
    ]);
  } catch {
    return <ApiOfflineNotice />;
  }

  return <InsuranceClient initialDashboard={dashboard} initialPolicies={policies} />;
}
