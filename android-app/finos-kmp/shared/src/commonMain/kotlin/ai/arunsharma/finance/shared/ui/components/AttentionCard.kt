package ai.arunsharma.finance.shared.ui.components

import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

// A dismissible-looking (but tap-to-fix, not dismissible) amber warning card for
// things that need the user's attention — connection errors, SMS sync health, etc.
// Shared so every "N things need attention" surface on the Dashboard looks and
// behaves the same way.
@Composable
fun AttentionCard(
    title: String,
    issues: List<String>,
    ctaText: String,
    onClick: () -> Unit,
) {
    FinCard(
        modifier = Modifier.clickable(onClick = onClick),
        borderColor = NocturneColors.Amber,
    ) {
        Row(verticalAlignment = Alignment.Top) {
            Icon(
                Icons.Filled.WarningAmber,
                contentDescription = null,
                tint = NocturneColors.Amber,
                modifier = Modifier.height(18.dp),
            )
            Column(Modifier.padding(start = 8.dp)) {
                Text(title, style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
                Spacer(Modifier.height(2.dp))
                issues.forEach {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)
                }
                Spacer(Modifier.height(2.dp))
                Text(ctaText, style = MaterialTheme.typography.labelSmall, color = NocturneColors.Amber)
            }
        }
    }
}
