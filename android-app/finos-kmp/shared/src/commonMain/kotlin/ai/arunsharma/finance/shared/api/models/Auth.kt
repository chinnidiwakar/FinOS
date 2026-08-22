package ai.arunsharma.finance.shared.api.models

import kotlinx.serialization.Serializable

@Serializable
data class PersonInfo(
    val id: String,
    val name: String? = null,
    val email: String? = null,
    val role: String = "user",
    val is_active: Boolean = true,
)

@Serializable
data class LoginRequest(val email: String, val password: String)

@Serializable
data class SmsTokenResponse(val token: String)
