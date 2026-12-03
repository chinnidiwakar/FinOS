package ai.arunsharma.finance.shared.api

import ai.arunsharma.finance.shared.auth.TokenStore
import io.ktor.client.plugins.cookies.CookiesStorage
import io.ktor.http.Cookie
import io.ktor.http.Url

private const val SESSION_COOKIE = "finos_session"

class SettingsCookieStorage(private val tokenStore: TokenStore) : CookiesStorage {

    override suspend fun get(requestUrl: Url): List<Cookie> {
        val value = tokenStore.load() ?: return emptyList()
        return listOf(Cookie(name = SESSION_COOKIE, value = value))
    }

    override suspend fun addCookie(requestUrl: Url, cookie: Cookie) {
        if (cookie.name == SESSION_COOKIE) {
            if (cookie.value.isBlank() || cookie.maxAge == 0) {
                tokenStore.clear()
            } else {
                tokenStore.save(cookie.value)
            }
        }
    }

    override fun close() {}
}
