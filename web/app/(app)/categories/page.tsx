import { getServerApi } from "@/lib/api/server";
import { RulesClient } from "./rules-client";

export const dynamic = "force-dynamic";

export default async function CategoriesPage() {
  let rules: Awaited<ReturnType<typeof api.categories.listRules>> = [];
  let standardCategories: string[] = [];

  const api = await getServerApi();
  try {
    [rules, standardCategories] = await Promise.all([
      api.categories.listRules(),
      api.categories.standardList(),
    ]);
  } catch {
    // API offline
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight">Category Rules</h1>
        <p className="text-muted-foreground text-sm">
          Rules are applied in priority order (highest first). Use{" "}
          <code className="text-xs bg-muted px-1 py-0.5 rounded">contains</code>,{" "}
          <code className="text-xs bg-muted px-1 py-0.5 rounded">exact</code>, or{" "}
          <code className="text-xs bg-muted px-1 py-0.5 rounded">regex</code> to match
          transaction descriptions.
        </p>
      </div>

      <RulesClient initialRules={rules} categories={standardCategories} />
    </div>
  );
}
