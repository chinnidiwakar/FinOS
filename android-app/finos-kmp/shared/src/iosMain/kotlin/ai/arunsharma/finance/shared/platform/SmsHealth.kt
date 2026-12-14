package ai.arunsharma.finance.shared.platform

actual fun checkSmsHealth(): List<String> = emptyList()  // SMS is Android-only

actual suspend fun syncRecentSms(days: Int): SmsBackfillResult =
    SmsBackfillResult(matched = 0, forwarded = 0, failed = 0, error = "SMS is Android-only")
