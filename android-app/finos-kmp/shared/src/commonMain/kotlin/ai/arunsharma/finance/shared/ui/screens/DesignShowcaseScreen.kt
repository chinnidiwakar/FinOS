package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.ui.components.AmountSign
import ai.arunsharma.finance.shared.ui.components.CategoryChip
import ai.arunsharma.finance.shared.ui.components.ConnectionStatus
import ai.arunsharma.finance.shared.ui.components.FinBottomSheet
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.components.FinConnectionHeader
import ai.arunsharma.finance.shared.ui.components.FinEmptyState
import ai.arunsharma.finance.shared.ui.components.FinRow
import ai.arunsharma.finance.shared.ui.components.FinStatTile
import ai.arunsharma.finance.shared.ui.components.FinTabs
import ai.arunsharma.finance.shared.ui.components.FinTag
import ai.arunsharma.finance.shared.ui.components.PillButton
import ai.arunsharma.finance.shared.ui.components.PillFilterRow
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.TagVariant
import ai.arunsharma.finance.shared.ui.theme.Spacing
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Inbox
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

private val CATEGORIES = listOf("Food & Dining", "Groceries", "Rent", "Fuel", "Shopping", "Investments")
private val TABS = listOf("Expenses", "Income", "Review")

/**
 * Dev-only component showcase — every shared `Fin*` component in one scrollable
 * screen, for eyeballing in light/dark (automatic via [ai.arunsharma.finance.shared.ui.theme.FinOSTheme]'s
 * `isSystemInDarkTheme()`, flip the OS setting to check both). Deliberately not
 * linked from `AppDrawer` — mirrors web's unlinked `/design` route; a personal
 * single-user app doesn't need a permanent nav entry for a dev tool. See
 * docs/design/tokens.md.
 */
@Composable
fun DesignShowcaseScreen() {
    var selectedTab by remember { mutableStateOf(TABS[0]) }
    var switchOn by remember { mutableStateOf(true) }
    var multiSelected by remember { mutableStateOf(setOf(CATEGORIES[0], CATEGORIES[2])) }
    var sheetOpen by remember { mutableStateOf(false) }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = Spacing.md, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm),
    ) {
        item { SectionLabel("Buttons") }
        item {
            FinCard {
                Button(onClick = {}) { Text("Filled") }
                OutlinedButton(onClick = {}, modifier = Modifier.padding(top = Spacing.xs)) { Text("Outlined") }
                TextButton(onClick = {}, modifier = Modifier.padding(top = Spacing.xs)) { Text("Text button") }
            }
        }

        item { SectionLabel("Stat tile") }
        item { FinStatTile(label = "Net Worth", value = "₹24,79,560", sign = AmountSign.Positive, caption = "updated just now") }

        item { SectionLabel("Tags / Category chips") }
        item {
            FinCard {
                FinTag("Neutral", variant = TagVariant.Neutral)
                FinTag("Accent", variant = TagVariant.Accent)
                FinTag("Outline", variant = TagVariant.Outline)
                FinTag("Warning", variant = TagVariant.Warning)
            }
        }
        item {
            FinCard {
                CATEGORIES.take(4).forEach { CategoryChip(it) }
            }
        }

        item { SectionLabel("Connection header") }
        item {
            FinCard {
                FinConnectionHeader("Google", ConnectionStatus.Connected)
                FinConnectionHeader("MFCentral", ConnectionStatus.NeedsReconnect)
                FinConnectionHeader("IndMoney", ConnectionStatus.NotConnected)
            }
        }

        item { SectionLabel("Pill filter — single & multi-select") }
        item {
            PillFilterRow(
                options = CATEGORIES,
                selected = CATEGORIES[0],
                label = { it },
                onSelect = {},
            )
        }
        item {
            PillFilterRow(
                options = CATEGORIES,
                selected = multiSelected,
                label = { it },
                onToggle = { c -> multiSelected = if (c in multiSelected) multiSelected - c else multiSelected + c },
            )
        }

        item { SectionLabel("Tabs") }
        item {
            FinTabs(options = TABS, selected = selectedTab, label = { it }, onSelect = { selectedTab = it })
        }

        item { SectionLabel("Switch") }
        item {
            FinCard {
                Switch(checked = switchOn, onCheckedChange = { switchOn = it })
            }
        }

        item { SectionLabel("Row list") }
        item {
            FinCard(contentPadding = 0.dp) {
                FinRow(title = "Netflix", subtitle = "12 Jun · Entertainment", isLast = false)
                FinRow(title = "DMart", subtitle = "18 Jun · Groceries", isLast = true)
            }
        }

        item { SectionLabel("Empty state") }
        item {
            FinEmptyState(
                message = "No transactions match this filter.",
                icon = Icons.Filled.Inbox,
                actionLabel = "Clear filters",
                onAction = {},
            )
        }

        item { SectionLabel("Bottom sheet") }
        item {
            Button(onClick = { sheetOpen = true }) { Text("Open bottom sheet") }
        }
    }

    if (sheetOpen) {
        FinBottomSheet(onDismissRequest = { sheetOpen = false }) {
            Column(Modifier.fillMaxWidth().padding(horizontal = Spacing.md, vertical = Spacing.md)) {
                Text("FinBottomSheet content", style = MaterialTheme.typography.titleMedium)
                Text("Sheet body text.", style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}
