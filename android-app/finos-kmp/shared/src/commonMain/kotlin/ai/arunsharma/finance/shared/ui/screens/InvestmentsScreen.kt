package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.InvestmentHolding
import ai.arunsharma.finance.shared.api.models.PortfolioSummary
import ai.arunsharma.finance.shared.api.models.TypeSummary
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.ui.components.AmountSign
import ai.arunsharma.finance.shared.ui.components.AmountText
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.components.FinListCard
import ai.arunsharma.finance.shared.ui.components.FinRow
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.formatInr
import ai.arunsharma.finance.shared.ui.screens.viewmodels.InvestmentsViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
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
import kotlin.math.abs

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun InvestmentsScreen(vm: InvestmentsViewModel = koinViewModel()) {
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
            is UiState.Success -> InvestmentsContent(s.data)
        }
    }
}

@Composable
private fun InvestmentsContent(data: PortfolioSummary) {
    val tracked = data.by_type.filter { it.tracks_returns }
    val balanceOnly = data.by_type.filter { !it.tracks_returns }
    val holdingsByType = data.holdings.groupBy { it.holding_type }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item { PortfolioSummaryCard(data) }

        if (tracked.isNotEmpty()) {
            item { SectionLabel("Tracked Returns") }
            tracked.forEach { type ->
                item { TypeCard(type) }
                val holdings = holdingsByType[type.holding_type] ?: return@forEach
                if (holdings.isNotEmpty()) {
                    item {
                        FinListCard {
                            holdings.forEachIndexed { idx, h ->
                                HoldingRow(h, isLast = idx == holdings.lastIndex)
                            }
                        }
                    }
                }
            }
        }

        if (balanceOnly.isNotEmpty()) {
            item { SectionLabel("Balance Only") }
            balanceOnly.forEach { type ->
                item { TypeCard(type) }
                val holdings = holdingsByType[type.holding_type] ?: return@forEach
                if (holdings.isNotEmpty()) {
                    item {
                        FinListCard {
                            holdings.forEachIndexed { idx, h ->
                                HoldingRow(h, isLast = idx == holdings.lastIndex)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun PortfolioSummaryCard(data: PortfolioSummary) {
    FinCard {
        Text("Investments", style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(4.dp))
        AmountText(
            text = formatInr(data.total_current),
            sign = AmountSign.Neutral,
            style = MaterialTheme.typography.headlineMedium,
        )
        Spacer(Modifier.height(12.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column {
                Text("Invested", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(formatInr(data.total_invested), sign = AmountSign.Neutral, style = MaterialTheme.typography.bodyMedium)
            }
            Column {
                val sign = if (data.total_pnl >= 0) AmountSign.Positive else AmountSign.Negative
                val prefix = if (data.total_pnl >= 0) "+" else ""
                Text("P&L", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(
                    text = "$prefix${formatInr(abs(data.total_pnl))} ($prefix${"%.1f".format(data.total_pnl_pct)}%)",
                    sign = sign,
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
        }
    }
}

@Composable
private fun TypeCard(type: TypeSummary) {
    FinCard(contentPadding = 12.dp) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(type.label, style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
            AmountText(formatInr(type.current), sign = AmountSign.Neutral, style = MaterialTheme.typography.titleSmall)
        }
        if (type.tracks_returns && type.pnl != null && type.pnl_pct != null) {
            Spacer(Modifier.height(4.dp))
            val sign = if (type.pnl >= 0) AmountSign.Positive else AmountSign.Negative
            val prefix = if (type.pnl >= 0) "+" else ""
            AmountText(
                text = "$prefix${formatInr(abs(type.pnl))} (${"%.1f".format(type.pnl_pct)}%)",
                sign = sign,
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun HoldingRow(h: InvestmentHolding, isLast: Boolean) {
    val display = h.trading_symbol ?: h.nickname
    val subtitle = buildString {
        h.broker?.let { append(it) }
        if (h.quantity > 0) {
            if (isNotEmpty()) append(" · ")
            append("${"%.2f".format(h.quantity)} units")
        }
    }
    FinRow(
        title = display,
        subtitle = subtitle.ifEmpty { null },
        isLast = isLast,
        trailing = {
            val value = h.current_value ?: h.invested_value
            AmountText(formatInr(value), sign = AmountSign.Neutral, style = MaterialTheme.typography.bodyMedium)
        },
    )
}
