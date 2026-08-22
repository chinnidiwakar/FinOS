package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.PortfolioSummary
import io.ktor.client.call.body
import io.ktor.client.request.get

class InvestmentsRepo(private val api: FinosApi) {

    suspend fun getPortfolio(): Result<PortfolioSummary> = runCatching {
        api.client.get("/v1/investments/portfolio").body()
    }
}
