package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class InvestmentHolding(
    val id: String,
    val holding_type: String,
    val nickname: String,
    val trading_symbol: String? = null,
    val isin: String? = null,
    val quantity: Double,
    val invested_value: Double,
    val current_value: Double? = null,
    val pnl: Double? = null,
    val pnl_pct: Double? = null,
    val broker: String? = null,
    val balance_as_of: String? = null,
)

@Serializable
data class TypeSummary(
    val holding_type: String,
    val label: String,
    val count: Int,
    val invested: Double,
    val current: Double,
    val pnl: Double? = null,
    val pnl_pct: Double? = null,
    val tracks_returns: Boolean,
    val last_synced: String? = null,
)

@Serializable
data class PortfolioSummary(
    val total_invested: Double,
    val total_current: Double,
    val total_pnl: Double,
    val total_pnl_pct: Double,
    val last_synced: String? = null,
    val by_type: List<TypeSummary>,
    val holdings: List<InvestmentHolding>,
)
