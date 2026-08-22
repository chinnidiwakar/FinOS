package ai.arunsharma.finance.shared.ui.components

import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/**
 * Themed segmented tab row — M3 [TabRow]'s default indicator/content colors don't
 * pick up FinOS's accent without per-call-site overrides, so this bakes that in once.
 * Same generic (options, selected, label, onSelect) shape as [PillFilterRow] so the
 * two "pick one of N" components read as the same concept.
 *
 * Fixed-width [TabRow] when everything fits; pass [scrollable] for a long option list.
 */
@Composable
fun <T> FinTabs(
    options: List<T>,
    selected: T,
    label: (T) -> String,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
    scrollable: Boolean = false,
) {
    val selectedIndex = options.indexOf(selected).coerceAtLeast(0)

    val tabs: @Composable () -> Unit = {
        options.forEachIndexed { index, option ->
            Tab(
                selected = index == selectedIndex,
                onClick = { onSelect(option) },
                selectedContentColor = NocturneColors.Accent,
                unselectedContentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                text = { Text(label(option), style = MaterialTheme.typography.labelMedium) },
            )
        }
    }

    if (scrollable) {
        ScrollableTabRow(
            selectedTabIndex = selectedIndex,
            modifier = modifier.fillMaxWidth(),
            containerColor = MaterialTheme.colorScheme.surface,
            contentColor = NocturneColors.Accent,
            edgePadding = 0.dp,
            tabs = tabs,
        )
    } else {
        TabRow(
            selectedTabIndex = selectedIndex,
            modifier = modifier.fillMaxWidth(),
            containerColor = MaterialTheme.colorScheme.surface,
            contentColor = NocturneColors.Accent,
            tabs = tabs,
        )
    }
}
