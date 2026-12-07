package ai.arunsharma.finance.sms

import ai.arunsharma.finance.shared.auth.TokenStore
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.Data
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.TimeUnit

class SmsReceiver : BroadcastReceiver() {

    companion object {
        private const val TAG = "SmsReceiver"

        // Used only before the first successful SmsSenderConfigWorker sync (fresh
        // install / no connectivity yet) — after that, the backend-configured list
        // from TokenStore.loadSmsSenderPatterns() takes over. See docs/ctx/sms.md.
        private val FALLBACK_MONITORED_SENDERS = setOf(
            "jd-axisbk-s", "icicibk", "hdfcbk", "axisbk", "kotakb", "idbi", "idbibk", "yesbnk", "yesbk",
        )

        // OTPs, passwords, and other sensitive non-transaction content stay on device only.
        private val SENSITIVE_REGEX = Regex(
            """(?i).*\b(password|otp|verification|activation|passcode|osp|netsecure)\b.*"""
        )
    }

    private val tokenStore = TokenStore()

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return

        val monitoredSenders = tokenStore.loadSmsSenderPatterns() ?: FALLBACK_MONITORED_SENDERS

        val messages = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        // Reassemble multi-part bank SMS (>160 chars) per sender so ref numbers
        // at the end of a long message are never split into separate ingest calls.
        messages
            .filter { it.originatingAddress != null }
            .groupBy { it.originatingAddress!! }
            .forEach { (sender, parts) ->
                if (monitoredSenders.none { sender.lowercase().contains(it) }) return@forEach

                val body = parts.joinToString(separator = "") { it.messageBody ?: "" }
                if (body.isBlank()) return@forEach
                if (SENSITIVE_REGEX.matches(body)) {
                    Log.d(TAG, "Skipping sensitive SMS from $sender")
                    return@forEach
                }

                val timestampMillis = parts.first().timestampMillis
                val receivedAt = DateTimeFormatter.ISO_LOCAL_DATE_TIME
                    .withZone(ZoneId.systemDefault())
                    .format(Instant.ofEpochMilli(timestampMillis))

                val workData = Data.Builder()
                    .putString("sender", sender)
                    .putString("body", body)
                    .putString("received_at", receivedAt)
                    .build()

                val work = OneTimeWorkRequestBuilder<SmsForwardWorker>()
                    .setInputData(workData)
                    .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                    .build()

                WorkManager.getInstance(context).enqueue(work)
                Log.d(TAG, "SMS queued for forwarding from $sender (${parts.size} part(s))")
            }
    }
}
