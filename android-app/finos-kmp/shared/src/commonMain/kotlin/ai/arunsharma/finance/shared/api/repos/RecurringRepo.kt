package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.RecurringList
import io.ktor.client.call.body
import io.ktor.client.request.get

class RecurringRepo(private val api: FinosApi) {

    suspend fun list(): Result<RecurringList> = runCatching {
        api.client.get("/v1/recurring").body()
    }
}
