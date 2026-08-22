package ai.arunsharma.finance.shared.platform

data class SmsSenderSummary(
    val sender: String,
    val count: Int,
    val firstSeen: String,
    val lastSeen: String,
    val sample: String,
)

// Diagnostic-only: reads the on-device SMS inbox history and summarizes unique senders.
// Writes results to logcat (tag "SmsDiscovery") only — nothing is forwarded anywhere.
expect fun scanSmsInbox(): List<SmsSenderSummary>
