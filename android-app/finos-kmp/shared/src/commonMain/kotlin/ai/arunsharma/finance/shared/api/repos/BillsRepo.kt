package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.BillRead
import io.ktor.client.call.body
import io.ktor.client.request.get

class BillsRepo(private val api: FinosApi) {

    suspend fun getBills(): Result<List<BillRead>> = runCatching {
        api.client.get("/v1/bills").body()
    }
}
