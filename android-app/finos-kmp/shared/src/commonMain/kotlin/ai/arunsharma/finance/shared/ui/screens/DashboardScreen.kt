package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.ApiTransaction
import ai.arunsharma.finance.shared.api.models.DashboardSummary
import ai.arunsharma.finance.shared.api.models.MonthlySpend
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.common.monthLabel
import ai.arunsharma.finance.shared.common.shortDate
import ai.arunsharma.finance.shared.ui.components.AmountSign
import ai.arunsharma.finance.shared.ui.components.AttentionCard
import ai.arunsharma.finance.shared.ui.components.AmountText
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.components.FinListCard
import ai.arunsharma.finance.shared.ui.components.FinRow
import ai.arunsharma.finance.shared.ui.components.FinStatTile
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.amountSign
import ai.arunsharma.finance.shared.ui.components.formatInr
import ai.arunsharma.finance.shared.ui.screens.viewmodels.DashboardViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import ai.arunsharma.finance.shared.ui.theme.Spacing
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import org.koin.compose.viewmodel.koinViewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DashboardScreen(
    vm: DashboardViewModel = koinViewModel(),
    onNavigateToConnections: () -> Unit = {},
    onNavigateToSettings: () -> Unit = {},
) {
    val state by vm.state.collectAsState()
    val isRefreshing by vm.isRefreshing.collectAsState()
    val connectionIssues by vm.connectionIssues.collectAsState()
    val smsIssues by vm.smsIssues.collectAsState()
    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = vm::onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        when (val s = state) {
            is UiState.Loading -> LoadingContent()
            is UiState.Error   -> ErrorContent(s.message, vm::refresh)
            is UiState.Success -> DashboardContent(
                s.data, connectionIssues, smsIssues, onNavigateToConnections, onNavigateToSettings,
            )
        }
    }
}

@Composable
private fun DashboardContent(
    data: DashboardSummary,
    connectionIssues: List<String>,
    smsIssues: List<String>,
    onNavigateToConnections: () -> Unit,
    onNavigateToSettings: () -> Unit,
) {
    val thisMonth = data.monthly_spend.lastOrNull()
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = Spacing.md, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm),
    ) {
        if (smsIssues.isNotEmpty()) {
            item {
                AttentionCard(
                    title = if (smsIssues.size == 1) "SMS sync needs attention" else "${smsIssues.size} SMS sync issues need attention",
                    issues = smsIssues,
                    ctaText = "Tap to open Settings",
                    onClick = onNavigateToSettings,
                )
            }
        }
        if (connectionIssues.isNotEmpty()) {
            item {
                AttentionCard(
                    title = if (connectionIssues.size == 1) "A connection needs attention" else "${connectionIssues.size} connections need attention",
                    issues = connectionIssues,
                    ctaText = "Tap to open Connections",
                    onClick = onNavigateToConnections,
                )
            }
        }
        item { NetWorthCard(data.net_worth) }
        if (thisMonth != null) {
            item { MonthCard(thisMonth) }
        }
        if (data.recent_transactions.isNotEmpty()) {
            item { SectionLabel("Recent transactions") }
            item {
                FinListCard {
                    data.recent_transactions.take(8).forEachIndexed { idx, txn ->
                        TxnRow(txn, isLast = idx == minOf(7, data.recent_transactions.size - 1))
                    }
                }
            }
        }
    }
}

@Composable
private fun NetWorthCard(netWorth: Double) {
    FinStatTile(
        label = "Net Worth",
        value = formatInr(netWorth),
        sign = if (netWorth >= 0) AmountSign.Positive else AmountSign.Negative,
    )
}

@Composable
private fun MonthCard(ms: MonthlySpend) {
    FinCard {
        Text(monthLabel(ms.month), style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(8.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column {
                Text("Spent", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(
                    text = formatInr(kotlin.math.abs(ms.total)),
                    sign = AmountSign.Negative,
                    style = MaterialTheme.typography.titleMedium,
                )
            }
            Column {
                Text("Income", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(
                    text = formatInr(ms.income),
                    sign = if (ms.income > 0) AmountSign.Positive else AmountSign.Neutral,
                    style = MaterialTheme.typography.titleMedium,
                )
            }
            Column {
                Text("Txns", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                Text("${ms.txn_count}", style = MaterialTheme.typography.titleMedium, color = NocturneColors.Text)
            }
        }
    }
}

@Composable
private fun TxnRow(txn: ApiTransaction, isLast: Boolean) {
    val name = txn.merchant_clean?.takeIf { it.isNotBlank() } ?: txn.description_raw.take(30)
    val cat = txn.user_category ?: txn.category
    val subtitle = listOfNotNull(shortDate(txn.txn_date), cat).joinToString(" · ")
    FinRow(
        title = name,
        subtitle = subtitle,
        isLast = isLast,
        trailing = {
            AmountText(
                text = formatInr(txn.amount),
                sign = amountSign(txn.amount, txn.txn_type),
                style = MaterialTheme.typography.bodyMedium,
            )
        },
    )
}
