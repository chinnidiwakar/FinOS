package ai.arunsharma.finance.shared.ui.theme

import ai.arunsharma.finance.shared.generated.resources.Res
import ai.arunsharma.finance.shared.generated.resources.fraunces_semibold
import ai.arunsharma.finance.shared.generated.resources.inter_bold
import ai.arunsharma.finance.shared.generated.resources.inter_medium
import ai.arunsharma.finance.shared.generated.resources.inter_regular
import ai.arunsharma.finance.shared.generated.resources.inter_semibold
import androidx.compose.runtime.Composable
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import org.jetbrains.compose.resources.Font

/**
 * Brand fonts. [Display] (Fraunces) is the same variable-font asset the web app ships
 * (web/app/fonts/fraunces-var.woff2), instantiated to a static SemiBold/opsz-100 cut.
 * [Sans] (Inter) is bundled as four true static weight files — not one file with
 * synthetic bold — for body/UI text; a free, OFL-licensed match for a commercial
 * Proxima Nova-style geometric-humanist sans, widely used in fintech UI for its
 * screen legibility and tabular figures.
 */
object FinOSFonts {
    val Display: FontFamily
        @Composable get() = FontFamily(Font(Res.font.fraunces_semibold, weight = FontWeight.SemiBold))

    val Sans: FontFamily
        @Composable get() = FontFamily(
            Font(Res.font.inter_regular,  weight = FontWeight.Normal),
            Font(Res.font.inter_medium,   weight = FontWeight.Medium),
            Font(Res.font.inter_semibold, weight = FontWeight.SemiBold),
            Font(Res.font.inter_bold,     weight = FontWeight.Bold),
        )
}
