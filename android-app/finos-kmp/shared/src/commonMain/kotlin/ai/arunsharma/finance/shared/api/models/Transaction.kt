package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class ApiTransaction(
    val id: String,
    val txn_date: String,
    val txn_time: String? = null,
    val amount: Double,
    val txn_type: String,
    val description_raw: String,
    val merchant_clean: String? = null,
    val txn_ref: String? = null,
    val category: String? = null,
    val user_category: String? = null,
    val notes: String? = null,
    val account_id: String,
    val source: String,
    val confidence: String,
    val is_pending: Boolean,
    val observation_count: Int,
    val needs_review: Boolean,
)

@Serializable
data class PaginatedTransactions(
    val items: List<ApiTransaction>,
    val total: Int,
    val page: Int,
    val page_size: Int,
)
