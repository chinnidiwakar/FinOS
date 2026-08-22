import { getCategoryColor } from "@/lib/category-colors";
import { cn } from "@/lib/utils";

/**
 * Category pill: a color dot (from lib/category-colors.ts) + label, same neutral
 * pill chrome as Badge's `outline` variant. A dot instead of a filled-color
 * background keeps 22 category colors legible in both light and dark mode
 * without a per-theme variant of each. Mirrors ui/components/CategoryChip.kt.
 */
export function CategoryChip({ category, className }: { category: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 text-xs font-medium text-foreground",
        className
      )}
    >
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: getCategoryColor(category) }} />
      {category}
    </span>
  );
}
