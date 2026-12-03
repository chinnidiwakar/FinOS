package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.ConnectionRead
import ai.arunsharma.finance.shared.api.models.ConnectionsResponse
import ai.arunsharma.finance.shared.api.models.ProviderCard
import ai.arunsharma.finance.shared.api.repos.MFCentralStatus
import ai.arunsharma.finance.shared.auth.TokenStore
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.components.FinTag
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.TagVariant
import ai.arunsharma.finance.shared.ui.screens.viewmodels.ConnectionsViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import ai.arunsharma.finance.shared.platform.openMFCentralConnect
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import org.koin.compose.viewmodel.koinViewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConnectionsScreen(vm: ConnectionsViewModel = koinViewModel()) {
    val state by vm.state.collectAsState()
    val isRefreshing by vm.isRefreshing.collectAsState()
    val mfCentralStatus by vm.mfCentralStatus.collectAsState()
    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = vm::onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        when (val s = state) {
            is UiState.Loading -> LoadingContent()
            is UiState.Error   -> ErrorContent(s.message, vm::refresh)
            is UiState.Success -> ConnectionsContent(s.data, mfCentralStatus)
        }
    }
}

@Composable
private fun ConnectionsContent(data: ConnectionsResponse, mfCentralStatus: MFCentralStatus?) {
    val connected = data.providers.filter { it.connections.isNotEmpty() }
    val available = data.providers.filter { it.connections.isEmpty() && it.configured }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (connected.isNotEmpty()) {
            item { SectionLabel("Connected") }
            connected.forEach { provider ->
                item { ProviderCardView(provider) }
            }
        }

        if (available.isNotEmpty()) {
            item { SectionLabel("Available") }
            available.forEach { provider ->
                item { ProviderCardView(provider) }
            }
        }

        item { SectionLabel("Mutual Funds") }
        item { MFCentralConnectCard(mfCentralStatus) }

        item {
            val host = remember { TokenStore().loadServerHost() }
            Text(
                "To connect or disconnect accounts, visit the web app at $host/connections",
                style = MaterialTheme.typography.bodySmall,
                color = NocturneColors.TextMuted,
            )
        }
    }
}

@Composable
private fun MFCentralConnectCard(status: MFCentralStatus?) {
    val tokenConnected = status?.token_connected == true

    FinCard(contentPadding = 14.dp) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("MFCentral", style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
            when {
                status == null      -> {} // still loading — no tag yet, avoids a flash of "needs reconnect"
                tokenConnected       -> FinTag("Connected", variant = TagVariant.Accent)
                else                 -> FinTag("Needs reconnect", variant = TagVariant.Warning)
            }
        }
        Spacer(Modifier.height(4.dp))
        Text(
            if (tokenConnected) {
                "The nightly mutual fund sync uses this session — it expires after " +
                    "roughly 24h, with no automatic fallback. Reconnect here once it does."
            } else {
                "Log in here to power the nightly mutual fund sync. There's no automatic " +
                    "fallback if this expires (roughly every 24h) — the sync will fail until you reconnect."
            },
            style = MaterialTheme.typography.bodySmall,
            color = NocturneColors.TextMuted,
        )
        if (tokenConnected && status?.last_synced_at != null) {
            Spacer(Modifier.height(2.dp))
            Text(
                "Last synced: ${status.last_synced_at.take(10)} · ${status.holdings_count} holdings",
                style = MaterialTheme.typography.labelSmall,
                color = NocturneColors.TextMuted,
            )
        }
        Spacer(Modifier.height(10.dp))
        Button(onClick = { openMFCentralConnect() }) {
            Text(if (tokenConnected) "Reconnect" else "Connect / Refresh")
        }
    }
}

@Composable
private fun ProviderCardView(provider: ProviderCard) {
    FinCard(contentPadding = 14.dp) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(provider.display_name, style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
            if (provider.connections.isNotEmpty()) {
                FinTag("Connected", variant = TagVariant.Accent)
            } else {
                FinTag("Not connected", variant = TagVariant.Neutral)
            }
        }
        Spacer(Modifier.height(4.dp))
        Text(provider.description, style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)

        if (provider.connections.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Spacer(Modifier.height(8.dp))
            provider.connections.forEach { conn ->
                ConnectionDetail(conn)
            }
        }
    }
}

@Composable
private fun ConnectionDetail(conn: ConnectionRead) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        conn.external_account?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, color = NocturneColors.Text)
        }
        val lastSync = conn.last_synced_at?.take(10) ?: "Never synced"
        val syncLine = if (conn.auto_sync) "Auto-sync · Last: $lastSync" else "Manual sync · Last: $lastSync"
        Text(syncLine, style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
        conn.last_error?.let {
            Text("Error: $it", style = MaterialTheme.typography.labelSmall, color = NocturneColors.Negative)
        }
    }
}
