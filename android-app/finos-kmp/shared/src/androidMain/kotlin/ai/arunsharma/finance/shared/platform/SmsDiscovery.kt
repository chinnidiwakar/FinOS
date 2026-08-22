package ai.arunsharma.finance.shared.platform

import android.content.Context
import android.provider.Telephony
import android.util.Log
import java.io.File
import java.io.OutputStreamWriter
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import org.koin.core.context.GlobalContext

private const val TAG = "SmsDiscovery"
private const val OUTPUT_FILE_NAME = "sms_discovery.txt"

// Same shape as SmsReceiver's filter — OTPs/passwords never get logged, even as a sample.
private val SENSITIVE_REGEX = Regex(
    """(?i).*\b(password|otp|verification|activation|passcode|osp|netsecure)\b.*"""
)

actual fun scanSmsInbox(): List<SmsSenderSummary> {
    val context = GlobalContext.get().get<Context>()
    val formatter = DateTimeFormatter.ISO_LOCAL_DATE_TIME.withZone(ZoneId.systemDefault())

    data class Row(val sender: String, val body: String, val date: Long)
    val rows = mutableListOf<Row>()

    context.contentResolver.query(
        Telephony.Sms.CONTENT_URI,
        arrayOf(Telephony.Sms.ADDRESS, Telephony.Sms.BODY, Telephony.Sms.DATE),
        null,
        null,
        null,
    )?.use { cursor ->
        val addressIdx = cursor.getColumnIndexOrThrow(Telephony.Sms.ADDRESS)
        val bodyIdx = cursor.getColumnIndexOrThrow(Telephony.Sms.BODY)
        val dateIdx = cursor.getColumnIndexOrThrow(Telephony.Sms.DATE)
        while (cursor.moveToNext()) {
            val address = cursor.getString(addressIdx) ?: continue
            rows.add(Row(address, cursor.getString(bodyIdx) ?: "", cursor.getLong(dateIdx)))
        }
    }

    val summaries = rows.groupBy { it.sender }.map { (sender, messages) ->
        val sorted = messages.sortedBy { it.date }
        val sample = sorted.map { it.body }.firstOrNull { !SENSITIVE_REGEX.matches(it) }
            ?.take(160) ?: "[redacted]"
        SmsSenderSummary(
            sender = sender,
            count = sorted.size,
            firstSeen = formatter.format(Instant.ofEpochMilli(sorted.first().date)),
            lastSeen = formatter.format(Instant.ofEpochMilli(sorted.last().date)),
            sample = sample,
        )
    }.sortedByDescending { it.count }

    Log.i(TAG, "Found ${summaries.size} unique SMS senders (${rows.size} messages total)")

    // logcat's ring buffer silently drops entries once it fills — confirmed on a real device
    // with ~19k messages/~2.8k senders, some sender groups were entirely lost from logcat
    // despite being read correctly here. A file has no such size limit.
    runCatching {
        val outFile = File(context.getExternalFilesDir(null), OUTPUT_FILE_NAME)
        OutputStreamWriter(outFile.outputStream()).use { writer ->
            writer.write("Found ${summaries.size} unique SMS senders (${rows.size} messages total)\n")
            summaries.forEach {
                writer.write(
                    "${it.sender} | count=${it.count} | first=${it.firstSeen} | last=${it.lastSeen} | sample=${it.sample}\n"
                )
            }
        }
        Log.i(TAG, "Wrote full results to ${outFile.absolutePath}")
    }.onFailure {
        Log.e(TAG, "Failed to write discovery file", it)
    }

    return summaries
}
