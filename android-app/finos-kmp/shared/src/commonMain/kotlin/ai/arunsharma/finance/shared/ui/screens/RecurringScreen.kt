package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.RecurringList
import ai.arunsharma.finance.shared.api.models.RecurringSeriesRead
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.common.shortDate
import ai.arunsharma.finance.shared.ui.components.AmountSign
import ai.arunsharma.finance.shared.ui.components.AmountText
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinListCard
import ai.arunsharma.finance.shared.ui.components.FinRow
import ai.arunsharma.finance.shared.ui.components.FinTag
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.TagVariant
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.formatInr
import ai.arunsharma.finance.shared.ui.screens.viewmodels.RecurringViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors  // TextMuted
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.MaterialTheme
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
fun RecurringScreen(vm: RecurringViewModel = koinViewModel()) {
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
            is UiState.Success -> RecurringContent(s.data)
        }
    }
}

@Composable
private fun RecurringContent(data: RecurringList) {
    if (data.active.isEmpty() && data.candidates.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("No recurring series detected", color = NocturneColors.TextMuted, style = MaterialTheme.typography.bodyMedium)
        }
        return
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (data.candidates.isNotEmpty()) {
            item { SectionLabel("Needs review (${data.candidates.size})") }
            item {
                FinListCard {
                    data.candidates.forEachIndexed { idx, s ->
                        RecurringRow(s, isLast = idx == data.candidates.lastIndex)
                    }
                }
            }
        }

        if (data.active.isNotEmpty()) {
            item { SectionLabel("Active (${data.active.size})") }
            item {
                FinListCard {
                    data.active.forEachIndexed { idx, s ->
                        RecurringRow(s, isLast = idx == data.active.lastIndex)
                    }
                }
            }
        }
    }
}

@Composable
private fun RecurringRow(series: RecurringSeriesRead, isLast: Boolean) {
    val cadenceLabel = series.cadence.replaceFirstChar { it.uppercase() }
    val nextLine = series.next_expected?.let { "Next: ${shortDate(it)}" }
    val subtitle = listOfNotNull(cadenceLabel, nextLine).joinToString(" · ")

    FinRow(
        title = series.merchant_label,
        subtitle = subtitle,
        isLast = isLast,
        leading = if (series.status == "candidate") ({
            FinTag("?", variant = TagVariant.Neutral)
        }) else null,
        trailing = {
            AmountText(
                text = formatInr(series.typical_amount),
                sign = AmountSign.Neutral,
                style = MaterialTheme.typography.bodyMedium,
            )
        },
    )
}
