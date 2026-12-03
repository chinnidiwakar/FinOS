package ai.arunsharma.finance.sms

import ai.arunsharma.finance.shared.auth.TokenStore
import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

class SmsForwardWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    companion object {
        private const val TAG = "SmsForwardWorker"
        private const val INGEST_PATH = "/v1/ingest/sms"
    }

    private val tokenStore = TokenStore()

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val sender = inputData.getString("sender")
        val body   = inputData.getString("body")
        val receivedAt = inputData.getString("received_at")

        if (sender == null || body == null || receivedAt == null) {
            Log.e(TAG, "Missing input data")
            return@withContext Result.failure()
        }

        val smsToken = tokenStore.loadSmsToken()
        if (smsToken == null) {
            Log.w(TAG, "No SMS token — SMS from $sender not forwarded (open Settings to fix)")
            // Not a transient failure — don't retry until the user logs in
            return@withContext Result.failure()
        }

        try {
            val payload = JSONObject().apply {
                put("sender", sender)
                put("body", body)
                put("received_at", receivedAt)
            }.toString()

            val baseUrl = tokenStore.loadServerUrl().takeIf { it.isNotBlank() }
            if (baseUrl == null) {
                Log.w(TAG, "No Server URL configured — SMS from $sender not forwarded")
                return@withContext Result.failure()
            }
            val conn = (URL("$baseUrl$INGEST_PATH").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("X-API-Key", smsToken)
                connectTimeout = 15_000
                readTimeout    = 30_000
                doOutput = true
            }

            val code = try {
                OutputStreamWriter(conn.outputStream).use { it.write(payload) }
                conn.responseCode
            } finally {
                conn.disconnect()
            }

            when {
                code in 200..299 -> {
                    Log.d(TAG, "SMS forwarded from $sender — HTTP $code")
                    Result.success()
                }
                code == 401 -> {
                    // Token rotated server-side — the user must open Settings to refresh it
                    Log.w(TAG, "401 on SMS forward — token stale, clearing cached copy")
                    tokenStore.clearSmsToken()
                    Result.failure()
                }
                code >= 500 -> {
                    Log.w(TAG, "Server error $code forwarding SMS from $sender — will retry")
                    Result.retry()
                }
                else -> {
                    Log.e(TAG, "Unexpected HTTP $code forwarding SMS from $sender")
                    Result.failure()
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Network error forwarding SMS from $sender: ${e.message}")
            Result.retry()  // exponential backoff via BackoffPolicy.EXPONENTIAL (30s base)
        }
    }
}
