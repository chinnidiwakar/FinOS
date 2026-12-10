import { notFound } from "next/navigation";
import { getServerApi } from "@/lib/api/server";
import { ApiOfflineNotice } from "@/components/api-offline-notice";
import { PolicyDetailClient } from "./policy-detail-client";

export const dynamic = "force-dynamic";

export default async function InsurancePolicyDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const api = await getServerApi();
  try {
    const policy = await api.insurance.getPolicy(id);
    return <PolicyDetailClient policy={policy} />;
  } catch (err) {
    if (err instanceof Error && err.message.includes("404")) {
      notFound();
    }
    return <ApiOfflineNotice />;
  }
}
