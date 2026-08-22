package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

@Serializable
data class HoldingRead(
    val id: String,
    val holding_type: String,
    val nickname: String,
    val institution: String? = null,
    val currency: String,
    val is_asset: Boolean,
    val is_active: Boolean,
    val metadata: Map<String, JsonElement> = emptyMap(),
    val current_balance: Double? = null,
    val balance_as_of: String? = null,
)
