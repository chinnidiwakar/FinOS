package ai.arunsharma.finance.sms

import ai.arunsharma.finance.shared.auth.TokenStore
import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Fetches the backend-configurable SMS sender allowlist (GET /v1/ingest/sms/senders)
 * and caches it via TokenStore, so SmsReceiver forwards whatever senders are
 * configured server-side instead of a hardcoded on-device list. Same raw
 * HttpURLConnection + X-API-Key approach as SmsForwardWorker, for the same
 * reason: this token isn't the session cookie the shared Ktor client uses.
 */
class SmsSenderConfigWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    companion object {
        private const val TAG = "SmsSenderConfigWorker"
        private const val SENDERS_PATH = "/v1/ingest/sms/senders"
    }

    private val tokenStore = TokenStore()

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val smsToken = tokenStore.loadSmsToken()
        if (smsToken == null) {
            Log.d(TAG, "No SMS token yet — skipping sender-config sync")
            return@withContext Result.success()
        }

        try {
            val baseUrl = tokenStore.loadServerUrl().takeIf { it.isNotBlank() }
            if (baseUrl == null) {
                Log.d(TAG, "No Server URL configured — skipping sender-config sync")
                return@withContext Result.success()
            }
            val conn = (URL("$baseUrl$SENDERS_PATH").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                setRequestProperty("X-API-Key", smsToken)
                connectTimeout = 15_000
                readTimeout = 30_000
            }

            val (code, responseBody) = try {
                val status = conn.responseCode
                if (status !in 200..299) {
                    status to ""
                } else {
                    status to conn.inputStream.bufferedReader().use { it.readText() }
                }
            } finally {
                conn.disconnect()
            }

            if (code !in 200..299) {
                Log.w(TAG, "Sender-config fetch failed — HTTP $code")
                return@withContext if (code >= 500) Result.retry() else Result.failure()
            }

            val senders = JSONObject(responseBody).getJSONArray("senders")
            val patterns = (0 until senders.length()).map { senders.getJSONObject(it).getString("pattern") }

            if (patterns.isEmpty()) {
                // A real allowlist should never be empty — caching this would make
                // SmsReceiver's `loadSmsSenderPatterns() ?: FALLBACK` elvis check pass
                // straight through (empty list is non-null) and silently drop every
                // SMS forever, since a later good sync is the only thing that could
                // undo it. Leave whatever's cached (fallback or last-good list) alone
                // and retry instead of trusting a response that's almost certainly wrong.
                Log.w(TAG, "Sender-config response had zero patterns — not caching, will retry")
                return@withContext Result.retry()
            }

            tokenStore.saveSmsSenderPatterns(patterns)
            Log.d(TAG, "Synced ${patterns.size} SMS sender pattern(s)")
            Result.success()
        } catch (e: Exception) {
            Log.e(TAG, "Network error syncing SMS senders: ${e.message}")
            Result.retry()
        }
    }
}
