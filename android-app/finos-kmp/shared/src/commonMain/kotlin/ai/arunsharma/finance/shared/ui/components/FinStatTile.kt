package ai.arunsharma.finance.shared.ui.components

import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier

/**
 * KPI hero tile — an eyebrow label + a big sign-colored number, the pattern
 * repeated ad hoc as `NetWorthCard`/`MonthCard` in DashboardScreen.kt. Wraps
 * [FinCard] + [SectionLabel] + [AmountText] (`titleLarge`, matching web's
 * `text-kpi` role — see docs/design/tokens.md) rather than reimplementing any
 * of the three.
 */
@Composable
fun FinStatTile(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    sign: AmountSign = AmountSign.Neutral,
    caption: String? = null,
) {
    FinCard(modifier = modifier.fillMaxWidth()) {
        Column {
            SectionLabel(label)
            AmountText(
                text = value,
                sign = sign,
                style = MaterialTheme.typography.titleLarge,
            )
            if (caption != null) {
                androidx.compose.material3.Text(
                    text = caption,
                    style = MaterialTheme.typography.labelSmall,
                    color = NocturneColors.TextMuted,
                )
            }
        }
    }
}
