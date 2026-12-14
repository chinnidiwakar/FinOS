package ai.arunsharma.finance.shared.platform

// Human-readable list of things currently blocking SMS ingestion (permission
// revoked, battery optimization not exempted, no cached ingest token). Checked
// on every Dashboard load and surfaced immediately — SMS forwarding fails
// silently in the background otherwise, sometimes for weeks before anyone
// notices (see docs/ctx/sms.md incident history).
expect fun checkSmsHealth(): List<String>

data class SmsBackfillResult(
    val matched: Int,
    val forwarded: Int,
    val failed: Int,
    val error: String? = null,
)

expect suspend fun syncRecentSms(days: Int = 7): SmsBackfillResult
