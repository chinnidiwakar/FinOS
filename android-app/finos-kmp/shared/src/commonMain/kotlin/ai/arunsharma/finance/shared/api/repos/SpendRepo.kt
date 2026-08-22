package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.SpendSummary
import io.ktor.client.call.body
import io.ktor.client.request.get
import io.ktor.client.request.parameter

class SpendRepo(private val api: FinosApi) {

    suspend fun getSummary(month: String): Result<SpendSummary> = runCatching {
        api.client.get("/v1/spend/summary") {
            parameter("month", month)
        }.body()
    }
}
