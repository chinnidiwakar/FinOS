package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.platform.scanSmsInbox
import ai.arunsharma.finance.shared.platform.smsPermissionGranted
import ai.arunsharma.finance.shared.platform.syncRecentSms
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SettingsData
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SettingsViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import ai.arunsharma.finance.shared.ui.theme.Spacing
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.minimumInteractiveComponentSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.koin.compose.viewmodel.koinViewModel

@Composable
fun SettingsScreen(
    onLogout: () -> Unit,
    vm: SettingsViewModel = koinViewModel(),
) {
    val state by vm.state.collectAsState()
    val serverUrl by vm.serverUrl.collectAsState()

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = Spacing.md, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        when (val s = state) {
            is UiState.Loading -> {
                item {
                    FinCard {
                        Text("Loading account details…", style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)
                    }
                }
            }
            is UiState.Error -> {
                item {
                    FinCard {
                        Text(s.message, style = MaterialTheme.typography.bodySmall, color = NocturneColors.Negative)
                        Spacer(Modifier.height(Spacing.sm))
                        Button(onClick = { vm.load() }) {
                            Text("Retry")
                        }
                    }
                }
            }
            is UiState.Success -> {
                item { AccountCard(s.data) }
                if (s.data.smsToken.isNotEmpty()) {
                    item { SmsTokenCard(s.data.smsToken) }
                    item { SmsDiscoveryCard() }
                }
            }
        }
        item {
            ServerUrlCard(
                currentUrl = serverUrl,
                onSave = { url ->
                    vm.updateServerUrl(url)
                    vm.load()
                },
            )
        }
        item { LogoutCard(onLogout) }
    }
}

@Composable
private fun AccountCard(data: SettingsData) {
    FinCard {
        Text("Account", style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(10.dp))
        AccountRow("Name", data.person.name ?: "—")
        data.person.email?.let {
            HorizontalDivider(Modifier.padding(vertical = Spacing.sm), color = MaterialTheme.colorScheme.outlineVariant)
            AccountRow("Email", it)
        }
        HorizontalDivider(Modifier.padding(vertical = Spacing.sm), color = MaterialTheme.colorScheme.outlineVariant)
        AccountRow("Role", data.person.role.replaceFirstChar { it.uppercase() })
    }
}

@Composable
private fun AccountRow(label: String, value: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)
        Text(value, style = MaterialTheme.typography.bodySmall, color = NocturneColors.Text)
    }
}

@Composable
private fun SmsTokenCard(token: String) {
    var revealed by remember { mutableStateOf(false) }
    val masked = "••••••••" + token.takeLast(4)
    val permGranted = smsPermissionGranted()

    FinCard {
        Text("SMS Webhook Token", style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(10.dp))
        Text(
            text = if (revealed) token else masked,
            style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
            color = NocturneColors.Text,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(Spacing.sm))
        Text(
            text = if (revealed) "Hide" else "Tap to reveal",
            style = MaterialTheme.typography.labelSmall,
            color = NocturneColors.Accent,
            modifier = Modifier.minimumInteractiveComponentSize().clickable { revealed = !revealed },
        )
        HorizontalDivider(Modifier.padding(vertical = 10.dp), color = MaterialTheme.colorScheme.outlineVariant)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("SMS permission", style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)
            Text(
                text = if (permGranted) "Granted" else "Not granted",
                style = MaterialTheme.typography.bodySmall,
                color = if (permGranted) NocturneColors.Positive else NocturneColors.Amber,
            )
        }
        Spacer(Modifier.height(Spacing.sm))
        var syncStatus by remember { mutableStateOf<String?>(null) }
        var syncing by remember { mutableStateOf(false) }
        val scope = rememberCoroutineScope()
        Button(
            onClick = {
                syncing = true
                syncStatus = "Scanning last 7 days of SMS…"
                scope.launch {
                    val res = syncRecentSms(days = 7)
                    syncing = false
                    syncStatus = res.error ?: "Checked ${res.matched} SMS: ${res.forwarded} synced" +
                        if (res.failed > 0) ", ${res.failed} failed" else ""
                }
            },
            enabled = permGranted && !syncing,
        ) {
            Text(if (syncing) "Syncing SMS…" else "Retry last 7 days SMS")
        }
        syncStatus?.let {
            Spacer(Modifier.height(Spacing.xs))
            Text(it, style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)
        }
    }
}

@Composable
private fun SmsDiscoveryCard() {
    var status by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    FinCard {
        Text("SMS Sender Scan (diagnostic)", style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(10.dp))
        Text(
            "Reads your SMS inbox and writes a summary of unique senders to a file on-device " +
                "(and logcat, tag: SmsDiscovery). Nothing is sent anywhere.",
            style = MaterialTheme.typography.bodySmall,
            color = NocturneColors.TextMuted,
        )
        Spacer(Modifier.height(Spacing.sm))
        Button(
            onClick = {
                status = "Scanning…"
                scope.launch(Dispatchers.Default) {
                    val count = scanSmsInbox().size
                    status = "Found $count unique sender(s) — pull with: adb pull " +
                        "/sdcard/Android/data/ai.arunsharma.finance/files/sms_discovery.txt"
                }
            },
        ) {
            Text("Scan SMS senders")
        }
        status?.let {
            Spacer(Modifier.height(Spacing.sm))
            Text(it, style = MaterialTheme.typography.bodySmall, color = NocturneColors.Text)
        }
    }
}

@Composable
private fun ServerUrlCard(currentUrl: String, onSave: (String) -> Unit) {
    var draft by remember(currentUrl) { mutableStateOf(currentUrl) }
    var saved by remember { mutableStateOf(false) }

    FinCard {
        Text("Server URL", style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(
            value = draft,
            onValueChange = {
                draft = it
                saved = false
            },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
            colors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor   = NocturneColors.Accent,
                unfocusedBorderColor = NocturneColors.Neutral800,
                focusedTextColor     = NocturneColors.Text,
                unfocusedTextColor   = NocturneColors.Text,
                cursorColor          = NocturneColors.Accent,
            ),
        )
        Spacer(Modifier.height(Spacing.sm))
        Button(
            onClick = {
                onSave(draft)
                saved = true
            },
        ) {
            Text(if (saved) "Saved" else "Save server URL")
        }
    }
}

@Composable
private fun LogoutCard(onLogout: () -> Unit) {
    Column(Modifier.fillMaxWidth()) {
        Button(
            onClick = onLogout,
            modifier = Modifier.fillMaxWidth(),
            colors = ButtonDefaults.buttonColors(containerColor = NocturneColors.Negative),
        ) {
            Text("Log out")
        }
    }
}
