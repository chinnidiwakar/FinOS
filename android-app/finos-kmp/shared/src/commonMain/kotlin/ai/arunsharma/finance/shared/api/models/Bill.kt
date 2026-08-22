package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class BillRead(
    val id: String,
    val kind: String,
    val category: String? = null,
    val biller: String,
    val account_id: String? = null,
    val amount_due: Double,
    val min_due: Double? = null,
    val due_date: String,
    val statement_period: String? = null,
    val status: String,
    val display_status: String,
    val days_until_due: Int,
    val source: String,
    val paid_txn_id: String? = null,
    val paid_at: String? = null,
    val paid_via: String? = null,
    val updated_at: String,
)
