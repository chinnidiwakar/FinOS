package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class MonthlySpend(
    val month: String,
    val total: Double,
    val income: Double = 0.0,
    val txn_count: Int,
)

@Serializable
data class DashboardSummary(
    val monthly_spend: List<MonthlySpend>,
    val recent_transactions: List<ApiTransaction>,
    val total_transactions: Int,
    val accounts: List<HoldingRead>,
    val net_worth: Double,
    val total_investments: Double,
    val net_worth_as_of: String? = null,
)
