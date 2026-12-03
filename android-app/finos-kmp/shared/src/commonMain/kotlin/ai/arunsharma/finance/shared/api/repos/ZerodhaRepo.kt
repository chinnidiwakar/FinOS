package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import io.ktor.client.call.body
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.post
import io.ktor.client.request.put
import io.ktor.client.request.setBody
import io.ktor.http.ContentType
import io.ktor.http.contentType
import kotlinx.serialization.Serializable

@Serializable
data class ZerodhaStatus(
    val configured: Boolean,
    val token_connected: Boolean = false,
    val last_synced_at: String? = null,
    val holdings_count: Int = 0,
)

@Serializable
data class ZerodhaCredentialsPayload(
    val api_key: String,
    val api_secret: String,
)

@Serializable
data class ZerodhaLoginUrlResponse(
    val url: String,
)

@Serializable
data class ZerodhaSyncResult(
    val created: Int,
    val updated: Int,
    val skipped: Int,
    val stocks_count: Int = 0,
    val mf_count: Int = 0,
    val as_of: String,
    val total_invested: Double,
    val total_current: Double,
    val total_pnl: Double,
)

class ZerodhaRepo(private val api: FinosApi) {

    suspend fun getStatus(): Result<ZerodhaStatus> = runCatching {
        api.client.get("/v1/connectors/zerodha").body()
    }

    suspend fun saveCredentials(apiKey: String, apiSecret: String): Result<ZerodhaStatus> = runCatching {
        api.client.put("/v1/connectors/zerodha") {
            contentType(ContentType.Application.Json)
            setBody(ZerodhaCredentialsPayload(apiKey.trim(), apiSecret.trim()))
        }.body()
    }

    suspend fun getLoginUrl(): Result<String> = runCatching {
        api.client.get("/v1/connectors/zerodha/login-url").body<ZerodhaLoginUrlResponse>().url
    }

    suspend fun sync(): Result<ZerodhaSyncResult> = runCatching {
        api.client.post("/v1/connectors/zerodha/sync").body()
    }

    suspend fun disconnect(): Result<Unit> = runCatching {
        api.client.delete("/v1/connectors/zerodha")
        Unit
    }
}
