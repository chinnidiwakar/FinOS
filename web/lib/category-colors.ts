/**
 * Category -> color map. Hand-transcribed from docs/design/category-colors.json —
 * that JSON is the source of truth (keyed by api/schemas/categories.py::STANDARD_CATEGORIES),
 * this is its web reader. Keep in sync by hand; see docs/design/tokens.md.
 *
 * ui/theme/CategoryColors.kt is the other reader of the same JSON — the two must
 * always agree, which is the entire point of having one JSON instead of the two
 * independently-hand-picked palettes (CAT_COLORS/CAT_HEX) this replaces.
 */
const CATEGORY_COLORS: Record<string, string> = {
  "Food & Dining": "#f97316",
  "Groceries": "#84cc16",
  "Transport": "#0ea5e9",
  "Fuel": "#eab308",
  "Shopping": "#8b5cf6",
  "Entertainment": "#ec4899",
  "Health": "#ef4444",
  "Utilities": "#06b6d4",
  "Rent": "#fb923c",
  "Rent Received": "#f59e0b",
  "Salary": "#10b981",
  "Honorarium / Consulting": "#22c55e",
  "Business / Side Income": "#0d9488",
  "Interest Income": "#2dd4bf",
  "Dividend Income": "#14b8a6",
  "Investments": "#6366f1",
  "Transfer": "#94a3b8",
  "EMI": "#f43f5e",
  "Insurance": "#3b82f6",
  "Education": "#f59e0b",
  "Travel": "#38bdf8",
  "Banking Fees": "#94a3b8",
  "Credit Card Payment": "#94a3b8",
  "Refund": "#10b981",
  "Subscription": "#d946ef",
  "Lending": "#a855f7",
  "Other": "#9ca3af",
};
const DEFAULT_CATEGORY_COLOR = "#6366f1";

export function getCategoryColor(category: string | null | undefined): string {
  if (!category) return DEFAULT_CATEGORY_COLOR;
  return CATEGORY_COLORS[category] ?? DEFAULT_CATEGORY_COLOR;
}
