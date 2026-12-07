package ai.arunsharma.finance.bills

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
import java.math.BigDecimal
import java.net.HttpURLConnection
import java.net.URL
import java.text.NumberFormat
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray

/**
 * Daily ~9:00 AM check (plus foreground deduped check) for bills due today.
 *
 * Queries `GET /v1/bills`, filters for `status == "open"` with `due_date == today`
 * (or `days_until_due == 0`), and posts a local notification if not already
 * notified today for the same set of due bills.
 */
class BillDueWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    companion object {
        private const val TAG = "BillDueWorker"
        const val CHANNEL_ID = "bill_due_alerts"
        private const val NOTIFICATION_ID = 4201
        private const val BILLS_PATH = "/v1/bills"
        private const val PREFS_NAME = "bill_due_prefs"
        private const val KEY_LAST_DATE = "last_notified_date"
        private const val KEY_LAST_IDS = "last_notified_ids"

        fun createNotificationChannel(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                val channel = NotificationChannel(
                    CHANNEL_ID,
                    "Bill Due Reminders",
                    NotificationManager.IMPORTANCE_DEFAULT,
                ).apply {
                    description = "Daily reminder when one or more bills are due today."
                }
                manager.createNotificationChannel(channel)
            }
        }

        fun initialDelayTo9AmMillis(now: LocalDateTime = LocalDateTime.now()): Long {
            var next9Am = now.with(LocalTime.of(9, 0, 0, 0))
            if (!now.isBefore(next9Am)) {
                next9Am = next9Am.plusDays(1)
            }
            return Duration.between(now, next9Am).toMillis().coerceAtLeast(0L)
        }
    }

    private data class DueBill(
        val id: String,
        val biller: String,
        val amountDue: BigDecimal,
    )

    private val tokenStore = TokenStore()

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val baseUrl = tokenStore.loadServerUrl().takeIf { it.isNotBlank() }
            ?: return@withContext Result.success()
        val session = tokenStore.load()
            ?: return@withContext Result.success()

        try {
            val (code, body) = get("$baseUrl$BILLS_PATH", session)
            if (code == 401) {
                return@withContext Result.success()
            }
            if (code !in 200..299) {
                return@withContext if (code >= 500) Result.retry() else Result.success()
            }

            val todayStr = LocalDate.now().toString()
            val arr = JSONArray(body)
            val dueToday = mutableListOf<DueBill>()
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                if (obj.optString("status") != "open") continue
                val dueDate = obj.optString("due_date")
                val daysUntilDue = obj.optInt("days_until_due", -1)
                if (dueDate == todayStr || daysUntilDue == 0) {
                    val id = obj.optString("id")
                    val biller = obj.optString("biller").ifBlank { "Bill" }
                    val amt = obj.optString("amount_due").toBigDecimalOrNull() ?: BigDecimal.ZERO
                    dueToday.add(DueBill(id = id, biller = biller, amountDue = amt))
                }
            }

            if (dueToday.isEmpty()) {
                return@withContext Result.success()
            }

            val idsSignature = dueToday.map { it.id }.sorted().joinToString(",")
            val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            if (prefs.getString(KEY_LAST_DATE, null) == todayStr &&
                prefs.getString(KEY_LAST_IDS, null) == idsSignature
            ) {
                return@withContext Result.success()
            }

            if (notifyDueBills(dueToday)) {
                prefs.edit()
                    .putString(KEY_LAST_DATE, todayStr)
                    .putString(KEY_LAST_IDS, idsSignature)
                    .apply()
            }
            Result.success()
        } catch (e: Exception) {
            Log.w(TAG, "Error checking bills due today: ${e.message}")
            Result.retry()
        }
    }

    private fun get(url: String, sessionCookie: String): Pair<Int, String> {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            setRequestProperty("Cookie", "finos_session=$sessionCookie")
            connectTimeout = 15_000
            readTimeout = 30_000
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

    private fun formatInr(amount: BigDecimal): String {
        val fmt = NumberFormat.getNumberInstance(Locale("en", "IN")).apply {
            maximumFractionDigits = 0
            minimumFractionDigits = 0
        }
        return "₹${fmt.format(amount)}"
    }

    private fun notifyDueBills(bills: List<DueBill>): Boolean {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(applicationContext, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            Log.w(TAG, "POST_NOTIFICATIONS permission not granted — skipping bill notification")
            return false
        }

        createNotificationChannel(applicationContext)

        val intent = Intent(applicationContext, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingIntent = PendingIntent.getActivity(
            applicationContext,
            1,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val (title, text, bigText) = if (bills.size == 1) {
            val b = bills.first()
            val summary = "${formatInr(b.amountDue)} is due today."
            Triple("Bill due today: ${b.biller}", summary, null)
        } else {
            val total = bills.fold(BigDecimal.ZERO) { acc, b -> acc + b.amountDue }
            val summary = "${bills.joinToString(", ") { it.biller }} · Total ${formatInr(total)}"
            val lines = bills.joinToString("\n") { "• ${it.biller}: ${formatInr(it.amountDue)}" }
            Triple("${bills.size} bills due today", summary, lines)
        }

        val builder = NotificationCompat.Builder(applicationContext, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle(title)
            .setContentText(text)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)

        if (bigText != null) {
            builder.setStyle(NotificationCompat.BigTextStyle().bigText(bigText))
        }

        NotificationManagerCompat.from(applicationContext).notify(NOTIFICATION_ID, builder.build())
        return true
    }
}
