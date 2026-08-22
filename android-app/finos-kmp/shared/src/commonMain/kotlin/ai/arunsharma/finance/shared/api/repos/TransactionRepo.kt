package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.ApiTransaction
import ai.arunsharma.finance.shared.api.models.PaginatedTransactions
import io.ktor.client.call.body
import io.ktor.client.request.get
import io.ktor.client.request.parameter
import io.ktor.client.request.patch
import io.ktor.client.request.setBody
import io.ktor.http.ContentType
import io.ktor.http.contentType
import kotlinx.serialization.Serializable

class TransactionRepo(private val api: FinosApi) {

    suspend fun getTransactions(
        page: Int = 1,
        pageSize: Int = 50,
        search: String? = null,
        needsReview: Boolean = false,
        accountId: String? = null,
        fromDate: String? = null,
        toDate: String? = null,
        categories: List<String> = emptyList(),
    ): Result<PaginatedTransactions> = runCatching {
        api.client.get("/v1/transactions") {
            parameter("page", page)
            parameter("page_size", pageSize)
            if (search != null) parameter("search", search)
            if (needsReview) parameter("needs_review", true)
            if (accountId != null) parameter("account_id", accountId)
            if (fromDate != null) parameter("from_date", fromDate)
            if (toDate != null) parameter("to_date", toDate)
            categories.forEach { parameter("categories", it) }
        }.body()
    }

    @Serializable
    private data class CategoryUpdate(val user_category: String)

    @Serializable
    private data class NotesUpdate(val notes: String?)

    suspend fun updateCategory(id: String, userCategory: String): Result<ApiTransaction> = runCatching {
        api.client.patch("/v1/transactions/$id/category") {
            contentType(ContentType.Application.Json)
            setBody(CategoryUpdate(userCategory))
        }.body()
    }

    suspend fun updateNotes(id: String, notes: String?): Result<ApiTransaction> = runCatching {
        api.client.patch("/v1/transactions/$id/notes") {
            contentType(ContentType.Application.Json)
            setBody(NotesUpdate(notes))
        }.body()
    }
}
