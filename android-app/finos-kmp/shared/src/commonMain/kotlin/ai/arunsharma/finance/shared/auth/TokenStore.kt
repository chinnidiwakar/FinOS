package ai.arunsharma.finance.shared.auth

import com.russhwolf.settings.Settings
import com.russhwolf.settings.set

private const val KEY_SESSION = "finos_session"
private const val KEY_SMS_TOKEN = "finos_sms_token"
private const val KEY_SMS_SENDER_PATTERNS = "finos_sms_sender_patterns"
private const val KEY_SERVER_URL = "finos_server_url"

class TokenStore {
    companion object {
        const val DEFAULT_SERVER_URL = "http://10.0.2.2:8000"

        fun normalizeServerUrl(raw: String): String {
            val trimmed = raw.trim().trimEnd('/')
            if (trimmed.isEmpty()) return DEFAULT_SERVER_URL
            return if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
                trimmed
            } else {
                "https://$trimmed"
            }
        }
    }

    private val settings = Settings()

    fun save(value: String) { settings[KEY_SESSION] = value }
    fun load(): String? = settings.getStringOrNull(KEY_SESSION)?.takeIf { it.isNotBlank() }
    fun clear() { settings.remove(KEY_SESSION) }
    fun hasToken(): Boolean = load() != null

    fun saveServerUrl(url: String) {
        val trimmed = url.trim().trimEnd('/')
        if (trimmed.isEmpty()) {
            settings.remove(KEY_SERVER_URL)
        } else {
            settings[KEY_SERVER_URL] = normalizeServerUrl(trimmed)
        }
    }

    fun hasServerUrl(): Boolean = settings.getStringOrNull(KEY_SERVER_URL)?.isNotBlank() == true

    fun loadServerUrl(): String =
        settings.getStringOrNull(KEY_SERVER_URL)
            ?.takeIf { it.isNotBlank() }
            ?.let(::normalizeServerUrl)
            ?: DEFAULT_SERVER_URL

    fun loadServerHost(): String =
        loadServerUrl().removePrefix("https://").removePrefix("http://")

    fun saveSmsToken(token: String) { settings[KEY_SMS_TOKEN] = token }
    fun loadSmsToken(): String? = settings.getStringOrNull(KEY_SMS_TOKEN)
    fun clearSmsToken() { settings.remove(KEY_SMS_TOKEN) }

    // Backend-configurable SMS sender allowlist (GET /v1/ingest/sms/senders),
    // synced periodically by SmsSenderConfigWorker. Stored as a comma-joined
    // list of lowercase substrings — SmsReceiver reads this synchronously
    // (it's a BroadcastReceiver, can't hit the network inline), falling back
    // to a hardcoded set when this has never been populated.
    fun saveSmsSenderPatterns(patterns: List<String>) {
        settings[KEY_SMS_SENDER_PATTERNS] = patterns.joinToString(",")
    }
    fun loadSmsSenderPatterns(): List<String>? =
        settings.getStringOrNull(KEY_SMS_SENDER_PATTERNS)
            ?.split(",")
            ?.filter { it.isNotBlank() }
            ?.ifEmpty { null } // empty cache counts as "never populated" — let the fallback kick in
}
