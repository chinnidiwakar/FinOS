package ai.arunsharma.finance.shared.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider

@Composable
fun FinOSTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val palette = paletteFor(dark)

    CompositionLocalProvider(
        LocalFinOSPalette  provides palette,
        LocalPositiveColor provides palette.positive,
        LocalNegativeColor provides palette.negative,
        LocalAmberColor    provides palette.amber,
    ) {
        MaterialTheme(
            colorScheme = if (dark) finosDarkColorScheme() else finosLightColorScheme(),
            typography  = finosTypography(),
            shapes      = finosShapes(),
            content     = content,
        )
    }
}
