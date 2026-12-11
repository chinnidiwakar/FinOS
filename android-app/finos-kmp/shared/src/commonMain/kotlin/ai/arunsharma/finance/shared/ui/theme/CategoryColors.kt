package ai.arunsharma.finance.shared.ui.theme

import androidx.compose.ui.graphics.Color

/**
 * Category -> color map. Hand-transcribed from docs/design/category-colors.json —
 * that JSON is the source of truth (keyed by api/schemas/categories.py::STANDARD_CATEGORIES),
 * this is its Compose reader. Keep in sync by hand; see docs/design/tokens.md.
 *
 * web/lib/category-colors.ts is the other reader of the same JSON — the two must
 * always agree, which is the entire point of having one JSON instead of two
 * independently-hand-picked palettes (the bug this replaces, see tokens.md).
 */
object CategoryColors {
    private val map = mapOf(
        "Food & Dining" to Color(0xFFF97316),
        "Groceries" to Color(0xFF84CC16),
        "Transport" to Color(0xFF0EA5E9),
        "Fuel" to Color(0xFFEAB308),
        "Shopping" to Color(0xFF8B5CF6),
        "Entertainment" to Color(0xFFEC4899),
        "Health" to Color(0xFFEF4444),
        "Utilities" to Color(0xFF06B6D4),
        "Rent" to Color(0xFFFB923C),
        "Rent Received" to Color(0xFFF59E0B),
        "Salary" to Color(0xFF10B981),
        "Honorarium / Consulting" to Color(0xFF22C55E),
        "Business / Side Income" to Color(0xFF0D9488),
        "Interest Income" to Color(0xFF2DD4BF),
        "Dividend Income" to Color(0xFF14B8A6),
        "Investments" to Color(0xFF6366F1),
        "Transfer" to Color(0xFF94A3B8),
        "EMI" to Color(0xFFF43F5E),
        "Insurance" to Color(0xFF3B82F6),
        "Education" to Color(0xFFF59E0B),
        "Travel" to Color(0xFF38BDF8),
        "Banking Fees" to Color(0xFF94A3B8),
        "Credit Card Payment" to Color(0xFF94A3B8),
        "Refund" to Color(0xFF10B981),
        "Subscription" to Color(0xFFD946EF),
        "Lending" to Color(0xFFA855F7),
        "Other" to Color(0xFF9CA3AF),
    )
    private val default = Color(0xFF6366F1)

    fun forCategory(category: String?): Color = map[category] ?: default
}
