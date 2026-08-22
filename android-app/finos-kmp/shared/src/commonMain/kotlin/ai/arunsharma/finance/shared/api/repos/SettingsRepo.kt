package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.PersonInfo
import ai.arunsharma.finance.shared.api.models.SmsTokenResponse
import io.ktor.client.call.body
import io.ktor.client.request.get

class SettingsRepo(private val api: FinosApi) {

    suspend fun getMe(): Result<PersonInfo> = runCatching {
        api.client.get("/v1/auth/me").body()
    }

    suspend fun getSmsToken(): Result<SmsTokenResponse> = runCatching {
        api.client.get("/v1/ingest/sms/token").body()
    }
}
