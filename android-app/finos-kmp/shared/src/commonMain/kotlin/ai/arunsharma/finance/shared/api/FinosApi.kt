package ai.arunsharma.finance.shared.api

import ai.arunsharma.finance.shared.auth.SessionEventBus
import ai.arunsharma.finance.shared.auth.TokenStore
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.api.createClientPlugin
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.client.plugins.cookies.HttpCookies
import io.ktor.client.plugins.defaultRequest
import io.ktor.http.HttpStatusCode
import io.ktor.serialization.kotlinx.json.json
import kotlinx.serialization.json.Json

class FinosApi(tokenStore: TokenStore, sessionEventBus: SessionEventBus) {

    companion object {
        // These already carry their own credential/session-state handling — a 401
        // from either one is expected user-facing behavior, not a dead session to react to.
        private val AUTH_PATHS = setOf("/v1/auth/login", "/v1/auth/logout")
    }

    private val sessionExpiryPlugin = createClientPlugin("SessionExpiryPlugin") {
        onResponse { response ->
            if (response.status == HttpStatusCode.Unauthorized &&
                response.call.request.url.encodedPath !in AUTH_PATHS
            ) {
                sessionEventBus.notifyUnauthorized()
            }
        }
    }

    val client = createHttpClient {
        expectSuccess = true

        install(HttpTimeout) {
            requestTimeoutMillis = 15_000
            connectTimeoutMillis = 10_000
            socketTimeoutMillis  = 15_000
        }
        install(ContentNegotiation) {
            json(Json { ignoreUnknownKeys = true })
        }
        install(HttpCookies) {
            storage = SettingsCookieStorage(tokenStore)
        }
        install(sessionExpiryPlugin)
        defaultRequest {
            val base = tokenStore.loadServerUrl()
            if (base.isNotBlank()) {
                url(base)
            }
        }
    }
}
