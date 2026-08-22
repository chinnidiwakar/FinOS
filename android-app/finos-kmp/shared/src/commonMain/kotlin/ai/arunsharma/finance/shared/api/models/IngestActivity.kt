package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class IngestEvent(
    val id: String,
    val channel: String,
    val status: String,
    val sender: String? = null,
    val raw_body: String? = null,
    val bank: String? = null,
    val last4: String? = null,
    val amount: Double? = null,
    val direction: String? = null,
    val error: String? = null,
    val txn_id: String? = null,
    val received_at: String? = null,
    val processed_at: String,
)
