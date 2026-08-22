package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.DashboardSummary
import io.ktor.client.call.body
import io.ktor.client.request.get

class DashboardRepo(private val api: FinosApi) {

    suspend fun getSummary(): Result<DashboardSummary> = runCatching {
        api.client.get("/v1/dashboard/summary").body()
    }
}
