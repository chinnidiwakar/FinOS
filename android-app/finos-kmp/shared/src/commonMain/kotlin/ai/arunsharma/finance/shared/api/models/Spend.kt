package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class CategorySpend(
    val category: String,
    val total: Double,
    val txn_count: Int,
    val user_set_count: Int,
    val pct: Double,
    val prev_total: Double = 0.0,
)

@Serializable
data class DailySpend(
    val day: String,
    val total: Double,
)

@Serializable
data class SpendSummary(
    val month: String,
    val total_spend: Double,
    val total_income: Double,
    val prev_total_spend: Double = 0.0,
    val prev_total_income: Double = 0.0,
    val daily_spend: List<DailySpend> = emptyList(),
    val prev_daily_spend: List<DailySpend> = emptyList(),
    val provisional_count: Int = 0,
    val provisional_spend: Double = 0.0,
    val uncategorized_count: Int,
    val auto_cat_count: Int,
    val user_cat_count: Int,
    val review_count: Int = 0,
    val categories: List<CategorySpend>,
    val income_categories: List<CategorySpend> = emptyList(),
)
