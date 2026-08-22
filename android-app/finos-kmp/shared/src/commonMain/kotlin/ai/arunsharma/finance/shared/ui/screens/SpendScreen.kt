package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.CategorySpend
import ai.arunsharma.finance.shared.api.models.SpendSummary
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.common.currentYearMonth
import ai.arunsharma.finance.shared.common.monthLabel
import ai.arunsharma.finance.shared.common.nextMonth
import ai.arunsharma.finance.shared.common.prevMonth
import ai.arunsharma.finance.shared.ui.components.AmountSign
import ai.arunsharma.finance.shared.ui.components.AmountText
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.formatInr
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SpendViewModel
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import ai.arunsharma.finance.shared.ui.theme.Spacing
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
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
fun SpendScreen(vm: SpendViewModel = koinViewModel()) {
    val state by vm.state.collectAsState()
    val month by vm.month.collectAsState()
    val isRefreshing by vm.isRefreshing.collectAsState()

    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = vm::onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        Column(Modifier.fillMaxSize()) {
            MonthNavBar(
                month = month,
                onPrev = { vm.setMonth(prevMonth(month)) },
                onNext = { vm.setMonth(nextMonth(month)) },
                canGoNext = month < currentYearMonth(),
            )
            when (val s = state) {
                is UiState.Loading -> LoadingContent()
                is UiState.Error   -> ErrorContent(s.message, vm::refresh)
                is UiState.Success -> SpendContent(s.data)
            }
        }
    }
}

@Composable
private fun MonthNavBar(month: String, onPrev: () -> Unit, onNext: () -> Unit, canGoNext: Boolean) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = Spacing.sm, vertical = Spacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        IconButton(onClick = onPrev) {
            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Previous month", tint = NocturneColors.TextMuted)
        }
        Text(monthLabel(month), style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
        IconButton(onClick = onNext, enabled = canGoNext) {
            Icon(
                Icons.AutoMirrored.Filled.ArrowForward,
                contentDescription = "Next month",
                tint = if (canGoNext) NocturneColors.TextMuted else NocturneColors.Neutral700,
            )
        }
    }
}

@Composable
private fun SpendContent(data: SpendSummary) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = Spacing.md, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item { SpendSummaryCard(data) }

        if (data.categories.isNotEmpty()) {
            item { SectionLabel("Spending by category") }
            item {
                FinCard(contentPadding = 14.dp) {
                    data.categories.forEachIndexed { idx, cat ->
                        CategoryRow(cat)
                        if (idx < data.categories.lastIndex) {
                            Spacer(Modifier.height(12.dp))
                        }
                    }
                }
            }
        } else if (data.income_categories.isEmpty()) {
            item {
                Box(
                    modifier = Modifier.fillMaxWidth().padding(top = 48.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        "No transactions this month",
                        style = MaterialTheme.typography.bodyMedium,
                        color = NocturneColors.TextMuted,
                    )
                }
            }
        }

        if (data.income_categories.isNotEmpty()) {
            item { SectionLabel("Income") }
            item {
                FinCard(contentPadding = 14.dp) {
                    data.income_categories.forEachIndexed { idx, cat ->
                        CategoryRow(cat, isIncome = true)
                        if (idx < data.income_categories.lastIndex) {
                            Spacer(Modifier.height(12.dp))
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SpendSummaryCard(data: SpendSummary) {
    FinCard {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column {
                Text("Spent", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(
                    text = formatInr(data.total_spend),
                    sign = AmountSign.Negative,
                    style = MaterialTheme.typography.titleLarge,
                )
            }
            Column(horizontalAlignment = Alignment.End) {
                Text("Income", style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                AmountText(
                    text = formatInr(data.total_income),
                    sign = if (data.total_income > 0) AmountSign.Positive else AmountSign.Neutral,
                    style = MaterialTheme.typography.titleLarge,
                )
            }
        }
        if (data.review_count > 0) {
            Spacer(Modifier.height(Spacing.sm))
            Text(
                "${data.review_count} transactions need review",
                style = MaterialTheme.typography.labelSmall,
                color = NocturneColors.Amber,
            )
        }
    }
}

@Composable
private fun CategoryRow(cat: CategorySpend, isIncome: Boolean = false) {
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(
                text = cat.category,
                style = MaterialTheme.typography.bodySmall,
                color = NocturneColors.Text,
                modifier = Modifier.weight(1f),
            )
            AmountText(
                text = formatInr(cat.total),
                sign = if (isIncome) AmountSign.Positive else AmountSign.Neutral,
                style = MaterialTheme.typography.bodySmall,
            )
        }
        LinearProgressIndicator(
            progress = { (cat.pct.toFloat() / 100f).coerceIn(0f, 1f) },
            modifier = Modifier.fillMaxWidth().height(3.dp),
            color = if (isIncome) NocturneColors.Positive else NocturneColors.Accent,
            trackColor = NocturneColors.Neutral800,
        )
    }
}
