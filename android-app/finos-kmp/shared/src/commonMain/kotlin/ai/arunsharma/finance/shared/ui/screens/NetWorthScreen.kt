package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.DashboardSummary
import ai.arunsharma.finance.shared.api.models.HoldingRead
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
import ai.arunsharma.finance.shared.ui.screens.viewmodels.NetWorthViewModel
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

private val TYPE_ORDER = listOf("savings", "current", "credit_card", "fd", "ppf", "nps", "gold", "other")

private fun typeName(type: String) = when (type) {
    "savings"     -> "Savings Account"
    "current"     -> "Current Account"
    "credit_card" -> "Credit Cards"
    "fd"          -> "Fixed Deposits"
    "ppf"         -> "PPF"
    "nps"         -> "NPS"
    "gold"        -> "Gold"
    else          -> type.replace('_', ' ').split(" ").joinToString(" ") { it.replaceFirstChar { c -> c.uppercase() } }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NetWorthScreen(vm: NetWorthViewModel = koinViewModel()) {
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
            is UiState.Success -> NetWorthContent(s.data)
        }
    }
}

@Composable
private fun NetWorthContent(data: DashboardSummary) {
    val active = data.accounts.filter { it.is_active }
    val accountAssets = active.filter { it.is_asset }.sumOf { it.current_balance ?: 0.0 }
    val liabilities = active.filter { !it.is_asset }.sumOf { kotlin.math.abs(it.current_balance ?: 0.0) }
    // total_investments covers EPF/MF/NPS/Gold/Stocks — not in accounts list
    val totalAssets = accountAssets + data.total_investments
    val byType = active.groupBy { it.holding_type }
    val orderedTypes = (TYPE_ORDER.filter { it in byType } + byType.keys.filterNot { it in TYPE_ORDER }).distinct()

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item { NetWorthCard(data.net_worth, totalAssets, liabilities) }

        if (data.total_investments > 0) {
            item { SectionLabel("Investments") }
            item {
                FinListCard {
                    FinRow(
                        title = "Portfolio (EPF · MF · NPS · Gold · Stocks)",
                        subtitle = "See Investments for details",
                        isLast = true,
                        trailing = {
                            AmountText(
                                text = formatInr(data.total_investments),
                                sign = AmountSign.Positive,
                                style = MaterialTheme.typography.bodyMedium,
                            )
                        },
                    )
                }
            }
        }

        orderedTypes.forEach { type ->
            val accounts = byType[type] ?: return@forEach
            item { SectionLabel(typeName(type)) }
            item {
                FinListCard {
                    accounts.forEachIndexed { idx, acc ->
                        AccountRow(acc, isLast = idx == accounts.lastIndex)
                    }
                }
            }
        }
    }
}

@Composable
private fun NetWorthCard(netWorth: Double, assets: Double, liabilities: Double) {
    FinCard {
        Text("Net Worth", style = MaterialTheme.typography.labelMedium, color = NocturneColors.TextMuted)
        Spacer(Modifier.height(4.dp))
        AmountText(
            text = formatInr(netWorth),
            sign = if (netWorth >= 0) AmountSign.Positive else AmountSign.Negative,
            style = MaterialTheme.typography.headlineMedium,
        )
        Spacer(Modifier.height(12.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column {
                Text("Assets", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(formatInr(assets), sign = AmountSign.Positive, style = MaterialTheme.typography.bodyMedium)
            }
            Column {
                Text("Liabilities", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(formatInr(liabilities), sign = AmountSign.Negative, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun AccountRow(acc: HoldingRead, isLast: Boolean) {
    val balance = acc.current_balance
    FinRow(
        title = acc.nickname,
        subtitle = acc.institution,
        isLast = isLast,
        trailing = {
            if (balance != null) {
                AmountText(
                    text = formatInr(kotlin.math.abs(balance)),
                    sign = if (!acc.is_asset) AmountSign.Negative else AmountSign.Neutral,
                    style = MaterialTheme.typography.bodyMedium,
                )
            } else {
                Text("—", color = NocturneColors.TextMuted, style = MaterialTheme.typography.bodyMedium)
            }
        },
    )
}
