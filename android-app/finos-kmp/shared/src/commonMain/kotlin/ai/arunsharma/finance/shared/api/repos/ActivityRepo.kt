package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.IngestEvent
import io.ktor.client.call.body
import io.ktor.client.request.get
import io.ktor.client.request.parameter

class ActivityRepo(private val api: FinosApi) {
    suspend fun listSms(limit: Int = 100, offset: Int = 0): Result<List<IngestEvent>> = runCatching {
        api.client.get("/v1/ingest/activity") {
            parameter("channel", "sms")
            parameter("limit", limit)
            parameter("offset", offset)
        }.body()
    }
}
