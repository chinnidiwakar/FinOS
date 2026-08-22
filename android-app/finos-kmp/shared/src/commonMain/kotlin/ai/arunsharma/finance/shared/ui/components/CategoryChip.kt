package ai.arunsharma.finance.shared.ui.components

import ai.arunsharma.finance.shared.ui.theme.CategoryColors
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/**
 * Category pill: a color dot (from [CategoryColors]) + label, same neutral-pill
 * chrome as [FinTag] so it reads as "part of the tag family" rather than a
 * one-off. A dot instead of a filled-color background keeps 22 category colors
 * legible against both Nocturne and Solstice without a per-theme variant of each.
 */
@Composable
fun CategoryChip(
    category: String,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier,
        shape = MaterialTheme.shapes.extraSmall,
        color = NocturneColors.Neutral800,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Surface(
                modifier = Modifier.size(8.dp),
                shape = CircleShape,
                color = CategoryColors.forCategory(category),
                content = {},
            )
            Text(
                text = category,
                style = MaterialTheme.typography.labelSmall,
                color = NocturneColors.Text,
            )
        }
    }
}
