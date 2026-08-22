package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.IngestEvent
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.common.shortDate
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.components.FinTag
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.TagVariant
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SmsActivityViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import ai.arunsharma.finance.shared.ui.theme.Spacing
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import org.koin.compose.viewmodel.koinViewModel

private fun statusVariant(status: String): TagVariant = when (status) {
    "inserted"    -> TagVariant.Accent
    "merged"      -> TagVariant.Accent
    else          -> TagVariant.Neutral
}

private fun statusLabel(status: String): String = when (status) {
    "inserted"    -> "Parsed"
    "merged"      -> "Matched"
    "skipped"     -> "Skipped"
    "duplicate"   -> "Duplicate"
    "parse_failed"-> "Parse failed"
    "no_account"  -> "No account"
    "error"       -> "Error"
    else          -> status.replaceFirstChar { it.uppercase() }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SmsActivityScreen(vm: SmsActivityViewModel = koinViewModel()) {
    val state by vm.state.collectAsState()
    val isRefreshing by vm.isRefreshing.collectAsState()
    val isLoadingMore by vm.isLoadingMore.collectAsState()
    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = vm::onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        when (val s = state) {
            is UiState.Loading -> LoadingContent()
            is UiState.Error   -> ErrorContent(s.message, vm::refresh)
            is UiState.Success -> SmsActivityContent(s.data, isLoadingMore, vm::loadMore)
        }
    }
}

@Composable
private fun SmsActivityContent(events: List<IngestEvent>, isLoadingMore: Boolean, onLoadMore: () -> Unit) {
    if (events.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("No SMS activity yet", style = MaterialTheme.typography.bodyMedium, color = NocturneColors.TextMuted)
                Spacer(Modifier.height(Spacing.xs))
                Text("SMS will appear here once received and forwarded.", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
            }
        }
        return
    }

    // Status summary strip
    val counts = events.groupBy { statusLabel(it.status) }.mapValues { it.value.size }

    val listState = rememberLazyListState()
    val shouldLoadMore by remember {
        derivedStateOf {
            val last = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            last >= events.size - 5
        }
    }
    LaunchedEffect(shouldLoadMore) {
        if (shouldLoadMore) onLoadMore()
    }

    LazyColumn(
        state = listState,
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(bottom = Spacing.md),
        verticalArrangement = Arrangement.spacedBy(0.dp),
    ) {
        item {
            LazyRow(
                contentPadding = PaddingValues(horizontal = Spacing.md, vertical = 10.dp),
                horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            ) {
                items(counts.entries.toList()) { (label, count) ->
                    FinTag("$label · $count", variant = statusVariant(
                        events.first { statusLabel(it.status) == label }.status
                    ))
                }
            }
        }
        item {
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        }
        items(events) { event ->
            EventRow(event)
            HorizontalDivider(
                modifier = Modifier.padding(start = Spacing.md),
                color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
            )
        }
        if (isLoadingMore) {
            item {
                Box(Modifier.fillMaxWidth().padding(vertical = Spacing.md), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(20.dp),
                        color = NocturneColors.Accent,
                    )
                }
            }
        }
    }
}

@Composable
private fun EventRow(event: IngestEvent) {
    var showDetail by remember { mutableStateOf(false) }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .defaultMinSize(minHeight = 48.dp)
            .clickable { showDetail = true }
            .padding(horizontal = Spacing.md, vertical = 10.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.Top,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(
                event.sender ?: "Unknown sender",
                style = MaterialTheme.typography.bodySmall,
                color = NocturneColors.Text,
            )
            val body = event.raw_body?.take(80) ?: event.error ?: ""
            if (body.isNotBlank()) {
                Spacer(Modifier.height(2.dp))
                Text(
                    body,
                    style = MaterialTheme.typography.labelSmall,
                    color = NocturneColors.TextMuted,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            val ts = event.received_at ?: event.processed_at
            Spacer(Modifier.height(3.dp))
            Text(
                shortDate(ts.take(10)),
                style = MaterialTheme.typography.labelSmall,
                color = NocturneColors.TextMuted,
            )
        }
        FinTag(statusLabel(event.status), variant = statusVariant(event.status))
    }

    if (showDetail) {
        EventDetailDialog(event, onDismiss = { showDetail = false })
    }
}

@Composable
private fun EventDetailDialog(event: IngestEvent, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("SMS Detail") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                DetailRow("Sender", event.sender ?: "—")
                DetailRow("Status", statusLabel(event.status))
                if (event.bank != null) DetailRow("Bank", "${event.bank} ···${event.last4 ?: ""}")
                if (event.amount != null) DetailRow("Amount", "₹${event.amount}")
                if (event.error != null) DetailRow("Error", event.error)
                val ts = event.received_at ?: event.processed_at
                DetailRow("Time", ts.take(16).replace("T", " "))
                if (!event.raw_body.isNullOrBlank()) {
                    Spacer(Modifier.height(Spacing.xs))
                    Text("Message", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                    Spacer(Modifier.height(2.dp))
                    Text(event.raw_body, style = MaterialTheme.typography.bodySmall, color = NocturneColors.Text)
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } },
    )
}

@Composable
private fun DetailRow(label: String, value: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
        Text(value, style = MaterialTheme.typography.bodySmall, color = NocturneColors.Text)
    }
}
