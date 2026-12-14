package ai.arunsharma.finance.shared.platform

import ai.arunsharma.finance.shared.auth.TokenStore
import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.PowerManager
import android.provider.Telephony
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import org.koin.core.context.GlobalContext
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val SMS_PERMISSIONS = arrayOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS)
private val FALLBACK_SENDER_PATTERNS = listOf(
    "jd-axisbk-s", "icicibk", "hdfcbk", "axisbk", "kotakb", "idbi", "idbibk", "yesbnk", "yesbk",
    "sbi", "sbicrd", "onecrd", "fedbnk",
)

actual fun checkSmsHealth(): List<String> {
    val context = GlobalContext.get().get<Context>()
    val issues = mutableListOf<String>()

    if (SMS_PERMISSIONS.any { ContextCompat.checkSelfPermission(context, it) != PackageManager.PERMISSION_GRANTED }) {
        issues += "SMS permission not granted — bank SMS won't sync"
    }

    val powerManager = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    if (!powerManager.isIgnoringBatteryOptimizations(context.packageName)) {
        issues += "Battery optimization may block SMS sync in the background"
    }

    if (TokenStore().loadSmsToken() == null) {
        issues += "SMS sync isn't set up on this device — open Settings once to fix"
    }

    return issues
}

actual suspend fun syncRecentSms(days: Int): SmsBackfillResult = withContext(Dispatchers.IO) {
    val context = GlobalContext.get().get<Context>()
    if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_SMS) != PackageManager.PERMISSION_GRANTED) {
        return@withContext SmsBackfillResult(0, 0, 0, "READ_SMS permission not granted")
    }
    val tokenStore = TokenStore()
    val smsToken = tokenStore.loadSmsToken()
        ?: return@withContext SmsBackfillResult(0, 0, 0, "No SMS webhook token configured")
    val baseUrl = tokenStore.loadServerUrl().takeIf { it.isNotBlank() }
        ?: return@withContext SmsBackfillResult(0, 0, 0, "No server URL configured")

    val patterns = tokenStore.loadSmsSenderPatterns().ifEmpty { FALLBACK_SENDER_PATTERNS }
    val cutoffMs = System.currentTimeMillis() - days.toLong() * 86_400_000L
    val isoFmt = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US)

    var matched = 0
    var forwarded = 0
    var failed = 0

    val projection = arrayOf(Telephony.Sms.ADDRESS, Telephony.Sms.BODY, Telephony.Sms.DATE)
    val cursor = context.contentResolver.query(
        Telephony.Sms.Inbox.CONTENT_URI,
        projection,
        "${Telephony.Sms.DATE} >= ?",
        arrayOf(cutoffMs.toString()),
        "${Telephony.Sms.DATE} ASC",
    ) ?: return@withContext SmsBackfillResult(0, 0, 0, "Could not query SMS inbox")

    cursor.use { c ->
        val addrIdx = c.getColumnIndex(Telephony.Sms.ADDRESS)
        val bodyIdx = c.getColumnIndex(Telephony.Sms.BODY)
        val dateIdx = c.getColumnIndex(Telephony.Sms.DATE)
        while (c.moveToNext()) {
            val sender = c.getString(addrIdx).orEmpty()
            val body = c.getString(bodyIdx).orEmpty()
            val ts = c.getLong(dateIdx)
            val senderLower = sender.lowercase()
            if (patterns.none { senderLower.contains(it) }) continue
            matched++
            try {
                val payload = JSONObject().apply {
                    put("sender", sender)
                    put("body", body)
                    put("received_at", isoFmt.format(Date(ts)))
                }.toString()
                val conn = (URL("$baseUrl/v1/ingest/sms").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    setRequestProperty("Content-Type", "application/json")
                    setRequestProperty("X-API-Key", smsToken)
                    connectTimeout = 10_000
                    readTimeout = 20_000
                    doOutput = true
                }
                val code = try {
                    OutputStreamWriter(conn.outputStream).use { it.write(payload) }
                    conn.responseCode
                } finally {
                    conn.disconnect()
                }
                if (code in 200..299) forwarded++ else failed++
            } catch (_: Exception) {
                failed++
            }
        }
    }

    SmsBackfillResult(matched = matched, forwarded = forwarded, failed = failed)
}
