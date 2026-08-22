package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.HoldingRead
import io.ktor.client.call.body
import io.ktor.client.request.get

class HoldingsRepo(private val api: FinosApi) {
    suspend fun list(): Result<List<HoldingRead>> = runCatching {
        api.client.get("/v1/holdings").body()
    }
}
