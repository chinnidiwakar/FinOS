package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class RecurringSeriesRead(
    val id: String,
    val merchant_label: String,
    val kind: String,
    val cadence: String,
    val confidence: String,
    val status: String,
    val typical_amount: Double,
    val amount_varies: Boolean,
    val occurrences: Int,
    val months_seen: Int,
    val median_gap_days: Int? = null,
    val first_seen: String? = null,
    val last_seen: String? = null,
    val next_expected: String? = null,
    val suggested_category: String? = null,
    val llm_verdict: String? = null,
)

@Serializable
data class RecurringList(
    val active: List<RecurringSeriesRead>,
    val candidates: List<RecurringSeriesRead>,
)
