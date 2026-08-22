package ai.arunsharma.finance.shared.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import ai.arunsharma.finance.shared.ui.theme.NocturneColors

/**
 * Single pill filter button — selected state fills with accent.
 * Matches the mockup's period/account/invType strip.
 */
@Composable
fun PillButton(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val containerColor = if (selected) NocturneColors.Accent else Color.Transparent
    val contentColor   = if (selected) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurface
    val borderColor    = if (selected) NocturneColors.Accent else MaterialTheme.colorScheme.outline

    OutlinedButton(
        onClick = onClick,
        modifier = modifier.height(48.dp),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 0.dp),
        shape = MaterialTheme.shapes.small,
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = containerColor,
            contentColor   = contentColor,
        ),
        border = androidx.compose.foundation.BorderStroke(1.dp, borderColor),
    ) {
        Text(label, style = MaterialTheme.typography.labelSmall)
    }
}

/**
 * Horizontally scrollable strip of [PillButton]s — single-select.
 */
@Composable
fun <T> PillFilterRow(
    options: List<T>,
    selected: T,
    label: (T) -> String,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    LazyRow(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        contentPadding = PaddingValues(horizontal = 0.dp),
    ) {
        items(options) { option ->
            PillButton(
                label = label(option),
                selected = option == selected,
                onClick = { onSelect(option) },
            )
        }
    }
}

/**
 * Multi-select variant of [PillFilterRow] — each pill toggles independently in [selected].
 */
@Composable
fun <T> PillFilterRow(
    options: List<T>,
    selected: Set<T>,
    label: (T) -> String,
    onToggle: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    LazyRow(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        contentPadding = PaddingValues(horizontal = 0.dp),
    ) {
        items(options) { option ->
            PillButton(
                label = label(option),
                selected = option in selected,
                onClick = { onToggle(option) },
            )
        }
    }
}
