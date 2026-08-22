package ai.arunsharma.finance.shared.auth

import com.russhwolf.settings.Settings
import com.russhwolf.settings.set

private const val KEY_SESSION = "finos_session"
private const val KEY_SMS_TOKEN = "finos_sms_token"
private const val KEY_SMS_SENDER_PATTERNS = "finos_sms_sender_patterns"

class TokenStore {
    private val settings = Settings()

    fun save(value: String) { settings[KEY_SESSION] = value }
    fun load(): String? = settings.getStringOrNull(KEY_SESSION)
    fun clear() { settings.remove(KEY_SESSION) }
    fun hasToken(): Boolean = settings.hasKey(KEY_SESSION)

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
