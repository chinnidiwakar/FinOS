package ai.arunsharma.finance.shared.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import ai.arunsharma.finance.shared.ui.theme.Elevation
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * Standard card matching the Nocturne `.card` component:
 * surface background, 1px outline border, medium corner radius.
 */
@Composable
fun FinCard(
    modifier: Modifier = Modifier,
    contentPadding: Dp = 14.dp,
    borderColor: Color = MaterialTheme.colorScheme.outlineVariant,
    content: @Composable ColumnScope.() -> Unit,
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.medium,
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, borderColor),
        tonalElevation = Elevation.resting.tonal,
        shadowElevation = Elevation.resting.shadow,
    ) {
        Column(modifier = Modifier.padding(contentPadding)) {
            content()
        }
    }
}

/** Zero-padding variant for cards whose rows manage their own padding (list cards). */
@Composable
fun FinListCard(
    modifier: Modifier = Modifier,
    borderColor: Color = MaterialTheme.colorScheme.outlineVariant,
    content: @Composable ColumnScope.() -> Unit,
) {
    FinCard(modifier = modifier, contentPadding = 0.dp, borderColor = borderColor, content = content)
}
