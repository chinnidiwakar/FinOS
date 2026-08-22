package ai.arunsharma.finance.shared.api.repos

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.models.LoginRequest
import ai.arunsharma.finance.shared.api.models.PersonInfo
import io.ktor.client.call.body
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.http.ContentType
import io.ktor.http.contentType

class AuthRepo(private val api: FinosApi) {

    suspend fun login(email: String, password: String): Result<PersonInfo> = runCatching {
        api.client.post("/v1/auth/login") {
            contentType(ContentType.Application.Json)
            setBody(LoginRequest(email, password))
        }.body()
    }

    suspend fun logout(): Result<Unit> = runCatching {
        api.client.post("/v1/auth/logout")
        Unit
    }
}
