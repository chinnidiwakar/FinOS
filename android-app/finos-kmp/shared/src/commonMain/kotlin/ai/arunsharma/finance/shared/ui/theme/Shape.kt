package ai.arunsharma.finance.shared.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Shapes
import androidx.compose.ui.unit.dp

// Matches Nocturne: --radius-sm 4px, --radius-md 8px, --radius-lg 14px
fun finosShapes() = Shapes(
    extraSmall = RoundedCornerShape(4.dp),   // tags, chips
    small      = RoundedCornerShape(8.dp),   // buttons, inputs
    medium     = RoundedCornerShape(14.dp),  // cards
    large      = RoundedCornerShape(20.dp),  // bottom sheets
    extraLarge = RoundedCornerShape(28.dp),  // dialogs
)
