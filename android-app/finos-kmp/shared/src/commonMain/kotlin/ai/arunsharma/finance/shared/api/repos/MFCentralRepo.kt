package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import io.ktor.client.call.body
import io.ktor.client.request.get
import io.ktor.client.request.put
import io.ktor.client.request.setBody
import io.ktor.http.ContentType
import io.ktor.http.contentType
import kotlinx.serialization.Serializable

@Serializable
data class MFCentralTokenPayload(
    val token: String,
    val req_id: String,
    val mobile: String,
)

@Serializable
data class SaveTokenResponse(val ok: Boolean, val verified: Boolean = false, val msg: String? = null)

@Serializable
data class MFCentralStatus(
    val configured: Boolean,
    val pan_masked: String? = null,
    val last_synced_at: String? = null,
    val holdings_count: Int = 0,
    // Mirrors the backend exactly: presence of a live Bearer token, not just
    // "was connected once" — sync_mfcentral clears it the moment MFCentral
    // rejects it, so this is an honest "needs reconnect" signal.
    val token_connected: Boolean = false,
)

/**
 * Hands off a Bearer token harvested from the in-app MFCentral WebView login
 * (see platform/MFCentralConnectActivity) to the backend's fast sync path —
 * PUT /v1/connectors/mfcentral/token, same session-cookie auth as every
 * other FinOS API call this app makes (not the per-device sms_ingest_token).
 */
class MFCentralRepo(private val api: FinosApi) {

    // Returns whether the backend actually verified the token works (a real
    // getportfolio call), not just that it was stored — a rejected token is
    // surfaced as Result.failure (backend responds 422 and clears it
    // server-side); Result.success(false) means it saved but couldn't be
    // verified yet (e.g. PAN not configured). 2026-08-07.
    suspend fun saveToken(token: String, reqId: String, mobile: String): Result<Boolean> = runCatching {
        api.client.put("/v1/connectors/mfcentral/token") {
            contentType(ContentType.Application.Json)
            setBody(MFCentralTokenPayload(token, reqId, mobile))
        }.body<SaveTokenResponse>().verified
    }

    suspend fun getStatus(): Result<MFCentralStatus> = runCatching {
        api.client.get("/v1/connectors/mfcentral").body()
    }
}
