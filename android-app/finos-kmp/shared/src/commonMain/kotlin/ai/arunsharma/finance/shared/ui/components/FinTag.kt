package ai.arunsharma.finance.shared.ui.components

import androidx.compose.foundation.border
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import ai.arunsharma.finance.shared.ui.theme.NocturneColors

enum class TagVariant { Neutral, Accent, Outline, Warning }

/**
 * Small pill badge matching Nocturne `.tag` variants:
 * Neutral = dark surface + light text
 * Accent  = accent-900 bg + accent-300 text
 * Outline = transparent + accent border
 * Warning = transparent + negative border/text (reuses the existing
 *   Negative token rather than adding a new color — "needs attention",
 *   not a hard failure state)
 */
@Composable
fun FinTag(
    label: String,
    modifier: Modifier = Modifier,
    variant: TagVariant = TagVariant.Neutral,
) {
    val (bg, textColor) = when (variant) {
        TagVariant.Neutral -> NocturneColors.Neutral800 to NocturneColors.Text
        TagVariant.Accent  -> NocturneColors.Accent800  to NocturneColors.Accent300
        TagVariant.Outline -> Color.Transparent         to NocturneColors.Accent
        TagVariant.Warning -> Color.Transparent         to NocturneColors.Negative
    }

    val borderMod = when (variant) {
        TagVariant.Outline -> modifier.border(1.dp, NocturneColors.Accent, MaterialTheme.shapes.extraSmall)
        TagVariant.Warning -> modifier.border(1.dp, NocturneColors.Negative, MaterialTheme.shapes.extraSmall)
        else -> modifier
    }

    Surface(
        modifier = borderMod,
        shape = MaterialTheme.shapes.extraSmall,
        color = bg,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = textColor,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
        )
    }
}
