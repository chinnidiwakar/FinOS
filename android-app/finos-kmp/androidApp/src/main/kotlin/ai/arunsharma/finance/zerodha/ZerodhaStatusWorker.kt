package ai.arunsharma.finance.zerodha

import ai.arunsharma.finance.MainActivity
import ai.arunsharma.finance.shared.auth.TokenStore
import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import java.net.HttpURLConnection
import java.net.URL
import java.time.Duration
import java.time.LocalDateTime
import java.time.LocalTime
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Daily ~10:00 AM check for Zerodha (Kite Connect) session validity.
 *
 * Kite Connect access tokens expire daily around 6:00 AM IST. If Zerodha is
 * configured, this worker checks its connection and triggers a sync; if the
 * token has expired (HTTP 401/400 or token_connected=false), it posts a local
 * notification prompting the user to re-login for fresh stock data.
 */
class ZerodhaStatusWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    companion object {
        private const val TAG = "ZerodhaStatusWorker"
        const val CHANNEL_ID = "zerodha_alerts"
        private const val NOTIFICATION_ID = 4101
        private const val STATUS_PATH = "/v1/connectors/zerodha"
        private const val SYNC_PATH = "/v1/connectors/zerodha/sync"

        fun createNotificationChannel(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                val channel = NotificationChannel(
                    CHANNEL_ID,
                    "Zerodha Connection Alerts",
                    NotificationManager.IMPORTANCE_DEFAULT,
                ).apply {
                    description = "Daily reminder when your Zerodha session expires and needs re-login."
                }
                manager.createNotificationChannel(channel)
            }
        }

        fun initialDelayTo10AmMillis(now: LocalDateTime = LocalDateTime.now()): Long {
            var next10Am = now.with(LocalTime.of(10, 0, 0, 0))
            if (!now.isBefore(next10Am)) {
                next10Am = next10Am.plusDays(1)
            }
            return Duration.between(now, next10Am).toMillis().coerceAtLeast(0L)
        }
    }

    private val tokenStore = TokenStore()

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val baseUrl = tokenStore.loadServerUrl().takeIf { it.isNotBlank() }
            ?: return@withContext Result.success()
        val session = tokenStore.load()
            ?: return@withContext Result.success()

        try {
            val (statusCode, statusBody) = request("GET", "$baseUrl$STATUS_PATH", session)
            if (statusCode == 401) {
                // FinOS session itself expired — skip silently.
                return@withContext Result.success()
            }
            if (statusCode !in 200..299) {
                return@withContext if (statusCode >= 500) Result.retry() else Result.success()
            }

            val json = JSONObject(statusBody)
            val configured = json.optBoolean("configured", false)
            if (!configured) {
                return@withContext Result.success()
            }

            val tokenConnected = json.optBoolean("token_connected", false)
            if (!tokenConnected) {
                notifyExpired()
                return@withContext Result.success()
            }

            // Token exists in DB, but Kite tokens expire every morning — verify via sync.
            val (syncCode, _) = request("POST", "$baseUrl$SYNC_PATH", session)
            when {
                syncCode == 401 || syncCode == 400 -> notifyExpired()
                syncCode >= 500 -> return@withContext Result.retry()
                else -> Log.d(TAG, "Daily Zerodha sync completed — HTTP $syncCode")
            }
            Result.success()
        } catch (e: Exception) {
            Log.w(TAG, "Error checking Zerodha status: ${e.message}")
            Result.retry()
        }
    }

    private fun request(method: String, url: String, sessionCookie: String): Pair<Int, String> {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            setRequestProperty("Cookie", "finos_session=$sessionCookie")
            connectTimeout = 15_000
            readTimeout = 30_000
            if (method == "POST") {
                doOutput = true
                setRequestProperty("Content-Length", "0")
            }
        }
        return try {
            val code = conn.responseCode
            val body = if (code in 200..299) {
                conn.inputStream.bufferedReader().use { it.readText() }
            } else {
                ""
            }
            code to body
        } finally {
            conn.disconnect()
        }
    }

    private fun notifyExpired() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(applicationContext, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            Log.w(TAG, "POST_NOTIFICATIONS permission not granted — skipping Zerodha notification")
            return
        }

        createNotificationChannel(applicationContext)

        val intent = Intent(applicationContext, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingIntent = PendingIntent.getActivity(
            applicationContext,
            0,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val notification = NotificationCompat.Builder(applicationContext, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("Zerodha connection expired")
            .setContentText("Log in again to refresh your stocks and mutual funds in FinOS.")
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .build()

        NotificationManagerCompat.from(applicationContext).notify(NOTIFICATION_ID, notification)
    }
}
