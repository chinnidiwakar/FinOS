package ai.arunsharma.finance.shared.ui.theme

import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** One elevation level: the pair of values a Compose [androidx.compose.material3.Surface] needs. */
data class ElevationLevel(val tonal: Dp, val shadow: Dp)

/**
 * Shared elevation scale — see docs/design/tokens.md. Mirrors web's warm-tinted
 * `boxShadow.resting/raised/overlay/modal` scale role-for-role; `resting` matches
 * [ai.arunsharma.finance.shared.ui.components.FinCard]'s pre-existing default so
 * adopting this token is a no-op for cards already at rest.
 */
object Elevation {
    val resting = ElevationLevel(tonal = 2.dp, shadow = 1.dp)
    val raised = ElevationLevel(tonal = 3.dp, shadow = 3.dp)
    val overlay = ElevationLevel(tonal = 4.dp, shadow = 6.dp)
    val modal = ElevationLevel(tonal = 6.dp, shadow = 8.dp)
}
