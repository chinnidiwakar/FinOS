package ai.arunsharma.finance.shared.ui.components

import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier

enum class ConnectionStatus { Connected, NeedsReconnect, NotConnected }

/**
 * Shared connector-card title row: name + status [FinTag], right-aligned —
 * the pattern already duplicated between `MFCentralConnectCard` and
 * `ProviderCardView` in ConnectionsScreen.kt. Mirrors web's
 * `ConnectorCardHeader`/`ConnectionStatusBadge`.
 */
@Composable
fun FinConnectionHeader(
    title: String,
    status: ConnectionStatus,
    modifier: Modifier = Modifier,
    statusLabel: String? = null,
) {
    Row(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
        val (label, variant) = when (status) {
            ConnectionStatus.Connected -> (statusLabel ?: "Connected") to TagVariant.Accent
            ConnectionStatus.NeedsReconnect -> (statusLabel ?: "Needs reconnect") to TagVariant.Warning
            ConnectionStatus.NotConnected -> (statusLabel ?: "Not connected") to TagVariant.Neutral
        }
        FinTag(label, variant = variant)
    }
}
