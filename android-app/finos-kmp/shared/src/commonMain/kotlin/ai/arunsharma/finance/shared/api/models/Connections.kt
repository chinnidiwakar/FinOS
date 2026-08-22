package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class ConnectionRead(
    val id: String,
    val provider: String,
    val external_account: String? = null,
    val status: String = "active",
    val auto_sync: Boolean = true,
    val last_synced_at: String? = null,
    val last_error: String? = null,
)

@Serializable
data class ProviderCard(
    val key: String,
    val display_name: String,
    val description: String,
    val configured: Boolean,
    val connections: List<ConnectionRead> = emptyList(),
)

@Serializable
data class ConnectionsResponse(
    val providers: List<ProviderCard>,
)
