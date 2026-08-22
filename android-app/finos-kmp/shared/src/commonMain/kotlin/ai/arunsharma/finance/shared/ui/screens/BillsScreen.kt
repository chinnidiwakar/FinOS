package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.BillRead
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.ui.components.AmountSign
import ai.arunsharma.finance.shared.ui.components.AmountText
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinListCard
import ai.arunsharma.finance.shared.ui.components.FinRow
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.formatInr
import ai.arunsharma.finance.shared.ui.screens.viewmodels.BillsViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import org.koin.compose.viewmodel.koinViewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BillsScreen(vm: BillsViewModel = koinViewModel()) {
    val state by vm.state.collectAsState()
    val isRefreshing by vm.isRefreshing.collectAsState()
    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = vm::onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        when (val s = state) {
            is UiState.Loading -> LoadingContent()
            is UiState.Error   -> ErrorContent(s.message, vm::refresh)
            is UiState.Success -> BillsContent(s.data)
        }
    }
}

@Composable
private fun BillsContent(bills: List<BillRead>) {
    val due     = bills.filter { it.status == "open" }.sortedBy { it.due_date }
    val history = bills.filter { it.status != "open" }.sortedByDescending { it.updated_at }

    if (bills.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("No bills", color = NocturneColors.TextMuted, style = MaterialTheme.typography.bodyMedium)
        }
        return
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (due.isNotEmpty()) {
            item { SectionLabel("Due") }
            item {
                FinListCard {
                    due.forEachIndexed { idx, bill ->
                        BillRow(bill, isLast = idx == due.lastIndex)
                    }
                }
            }
        } else {
            item {
                Text(
                    "All caught up",
                    style = MaterialTheme.typography.bodySmall,
                    color = NocturneColors.Positive,
                    modifier = Modifier.padding(bottom = 4.dp),
                )
            }
        }

        if (history.isNotEmpty()) {
            item { SectionLabel("History") }
            item {
                FinListCard {
                    history.take(20).forEachIndexed { idx, bill ->
                        BillRow(bill, isLast = idx == minOf(19, history.lastIndex))
                    }
                }
            }
        }
    }
}

private fun kindLabel(kind: String, category: String?): String = when {
    category != null -> category.replaceFirstChar { it.uppercase() }
    kind == "cc_statement" -> "Credit Card"
    kind == "utility"      -> "Utility"
    kind == "recurring"    -> "Subscription"
    else -> kind.replace('_', ' ').replaceFirstChar { it.uppercase() }
}

@Composable
private fun BillRow(bill: BillRead, isLast: Boolean) {
    val dueLine = when {
        bill.status != "open" -> bill.display_status.replaceFirstChar { it.uppercase() }
        bill.days_until_due < 0 -> "Overdue by ${-bill.days_until_due}d"
        bill.days_until_due == 0 -> "Due today"
        bill.days_until_due == 1 -> "Due tomorrow"
        else -> "Due in ${bill.days_until_due}d"
    }
    FinRow(
        title = bill.biller,
        subtitle = "${kindLabel(bill.kind, bill.category)} · $dueLine",
        isLast = isLast,
        trailing = {
            AmountText(
                text = formatInr(bill.amount_due),
                sign = when {
                    bill.status == "paid" -> AmountSign.Positive
                    bill.days_until_due < 0 && bill.status == "open" -> AmountSign.Negative
                    else -> AmountSign.Neutral
                },
                style = MaterialTheme.typography.bodyMedium,
            )
        },
        leading = {
            BillStatusDot(bill)
        },
    )
}

@Composable
private fun BillStatusDot(bill: BillRead) {
    val color = when {
        bill.status == "paid" || bill.status == "dismissed" -> NocturneColors.Positive
        bill.days_until_due < 0 -> NocturneColors.Negative
        bill.days_until_due <= 3 -> NocturneColors.Amber
        else -> NocturneColors.Accent
    }
    Surface(shape = MaterialTheme.shapes.extraSmall, color = color) {
        Box(Modifier.padding(4.dp))
    }
}
