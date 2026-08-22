package ai.arunsharma.finance.shared.ui.components

import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import ai.arunsharma.finance.shared.ui.theme.LocalAmberColor
import ai.arunsharma.finance.shared.ui.theme.LocalNegativeColor
import ai.arunsharma.finance.shared.ui.theme.LocalPositiveColor
import ai.arunsharma.finance.shared.ui.theme.NocturneColors

enum class AmountSign { Positive, Negative, Neutral, Amber }

/**
 * Renders a ₹ amount in monospace with the appropriate Nocturne semantic color.
 * Pass [sign] explicitly — avoids the bug where a credit-card payment credit
 * (positive number) should still be muted, not green.
 */
@Composable
fun AmountText(
    text: String,
    modifier: Modifier = Modifier,
    sign: AmountSign = AmountSign.Neutral,
    style: TextStyle = LocalTextStyle.current,
) {
    val positive = LocalPositiveColor.current
    val negative = LocalNegativeColor.current
    val amber    = LocalAmberColor.current

    val color = when (sign) {
        AmountSign.Positive -> positive
        AmountSign.Negative -> negative
        AmountSign.Amber    -> amber
        AmountSign.Neutral  -> NocturneColors.Text
    }

    Text(
        text = text,
        modifier = modifier,
        color = color,
        style = style.copy(fontFamily = FontFamily.Monospace),
    )
}

// ── Formatting helpers ────────────────────────────────────────────────────────

/** Formats a Double as Indian ₹ notation: ₹1,23,456 */
fun formatInr(amount: Double): String {
    val abs = kotlin.math.abs(amount)
    val intPart = abs.toLong()
    val fracPart = ((abs - intPart) * 100).toLong()

    val intFormatted = formatIndianInt(intPart)
    return if (fracPart == 0L) "₹$intFormatted" else "₹$intFormatted.${fracPart.toString().padStart(2, '0')}"
}

/** Formats with sign prefix: +₹X or −₹X (uses minus U+2212, not hyphen). */
fun formatInrSigned(amount: Double): String {
    val prefix = when {
        amount > 0  -> "+"
        amount < 0  -> "−"
        else        -> ""
    }
    return "$prefix${formatInr(amount)}"
}

/** Derives AmountSign from a transaction amount and type. */
fun amountSign(amount: Double, txnType: String): AmountSign = when {
    txnType == "cc_payment" || txnType == "transfer" -> AmountSign.Neutral
    amount >= 0 -> AmountSign.Positive
    else        -> AmountSign.Negative
}

private fun formatIndianInt(n: Long): String {
    if (n == 0L) return "0"
    val s = n.toString()
    if (s.length <= 3) return s
    val last3 = s.takeLast(3)
    val rest = s.dropLast(3)
    val grouped = rest.reversed().chunked(2).joinToString(",").reversed()
    return "$grouped,$last3"
}
