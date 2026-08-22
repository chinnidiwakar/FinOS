import { cn } from "@/lib/utils";

type StatTileSign = "positive" | "negative" | "neutral";

const SIGN_CLASS: Record<StatTileSign, string> = {
  positive: "text-positive",
  negative: "text-negative",
  neutral: "text-foreground",
};

/**
 * KPI hero tile — an eyebrow label + a big sign-colored number. Uses the
 * `text-kpi` type role (docs/design/tokens.md) so this reads at the same
 * visual weight as mobile's FinStatTile (`titleLarge`). Mirrors the ad hoc
 * net-worth hero markup previously hand-rolled per page.
 */
export function StatTile({
  label,
  value,
  sign = "neutral",
  caption,
  className,
}: {
  label: string;
  value: string;
  sign?: StatTileSign;
  caption?: string;
  className?: string;
}) {
  return (
    <div className={cn("rounded-lg border bg-card p-4 shadow-resting", className)}>
      <div className="text-label uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className={cn("text-kpi tabular-nums", SIGN_CLASS[sign])}>{value}</div>
      {caption && <div className="text-label-sm text-muted-foreground mt-1">{caption}</div>}
    </div>
  );
}
