package ai.arunsharma.finance.shared.ui.theme

import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

/** Every semantic color token the app draws on, independent of Material3's slot names. */
internal class FinOSPalette(
    val bg: Color,
    val surface: Color,
    val surfaceVar: Color,
    val text: Color,
    val textMuted: Color,
    val accent: Color,
    val accent300: Color,
    val accent400: Color,
    val accent800: Color,
    val accent900: Color,
    val neutral400: Color,
    val neutral700: Color,
    val neutral800: Color,
    val neutral900: Color,
    val positive: Color,
    val negative: Color,
    val amber: Color,
    val onErrorContainer: Color,
    val errorContainer: Color,
    val onError: Color,
    val outlineVariant: Color,
)

// ── Nocturne (dark) ────────────────────────────────────────────────────────────
private val Nocturne = FinOSPalette(
    bg          = Color(0xFF161826),
    surface     = Color(0xFF232532),
    surfaceVar  = Color(0xFF1E2033),
    text        = Color(0xFFE9E9ED),
    textMuted   = Color(0xFF9397AB),
    accent      = Color(0xFF3FBE84),
    accent300   = Color(0xFFB7ECD3),
    accent400   = Color(0xFF63D29E),
    accent800   = Color(0xFF1F5A3E),
    accent900   = Color(0xFF16321F),
    neutral400  = Color(0xFFB2B6CA),
    neutral700  = Color(0xFF595D6C),
    neutral800  = Color(0xFF3F424D),
    neutral900  = Color(0xFF292B31),
    positive    = Color(0xFF34D399),
    negative    = Color(0xFFF87171),
    amber       = Color(0xFFFBBF24),
    onError          = Color(0xFF1A0000),
    errorContainer   = Color(0xFF3D1616),
    onErrorContainer = Color(0xFFFCA5A5),
    outlineVariant   = Color(0xFF2E3048),
)

// ── Solstice (light) ────────────────────────────────────────────────────────────
private val Solstice = FinOSPalette(
    bg          = Color(0xFFF7F7FB),
    surface     = Color(0xFFFFFFFF),
    surfaceVar  = Color(0xFFF0EFF7),
    text        = Color(0xFF1A1B23),
    textMuted   = Color(0xFF6B6E80),
    accent      = Color(0xFF1E8F62),
    accent300   = Color(0xFFDCF2E7),
    accent400   = Color(0xFF2AA473),
    accent800   = Color(0xFF14523A),
    accent900   = Color(0xFFE3F5EC),
    neutral400  = Color(0xFFC7C9D6),
    neutral700  = Color(0xFF8388A0),
    neutral800  = Color(0xFFE4E5EC),
    neutral900  = Color(0xFFF0F0F5),
    positive    = Color(0xFF16A34A),
    negative    = Color(0xFFDC2626),
    amber       = Color(0xFFD97706),
    onError          = Color(0xFFFFFFFF),
    errorContainer   = Color(0xFFFCE8E8),
    onErrorContainer = Color(0xFF8C1A1A),
    outlineVariant   = Color(0xFFE0E1EA),
)

internal val LocalFinOSPalette = staticCompositionLocalOf { Nocturne }

/** Swaps the active palette — set once, at the theme root, in [FinOSTheme]. */
internal fun paletteFor(dark: Boolean) = if (dark) Nocturne else Solstice

/**
 * Theme-aware semantic color tokens. Every property here resolves against whichever
 * palette [FinOSTheme] provided (light or dark) — call sites don't need to change
 * when the app gains a second palette, they just read `NocturneColors.X` as before.
 */
object NocturneColors {
    val Bg:         Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.bg
    val Surface:    Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.surface
    val SurfaceVar: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.surfaceVar
    val Text:       Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.text
    val TextMuted:  Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.textMuted

    val Accent:    Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.accent
    val Accent300: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.accent300
    val Accent400: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.accent400
    val Accent800: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.accent800
    val Accent900: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.accent900

    val Neutral400: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.neutral400
    val Neutral700: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.neutral700
    val Neutral800: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.neutral800
    val Neutral900: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.neutral900

    val Positive: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.positive
    val Negative: Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.negative
    val Amber:    Color @Composable @ReadOnlyComposable get() = LocalFinOSPalette.current.amber
}

// ── CompositionLocals for colors with no Material3 slot ──────────────────────
val LocalPositiveColor = compositionLocalOf { Nocturne.positive }
val LocalNegativeColor = compositionLocalOf { Nocturne.negative }
val LocalAmberColor    = compositionLocalOf { Nocturne.amber }

// ── Material3 color schemes ───────────────────────────────────────────────────
fun finosDarkColorScheme() = Nocturne.toMaterialColorScheme(dark = true)
fun finosLightColorScheme() = Solstice.toMaterialColorScheme(dark = false)

private fun FinOSPalette.toMaterialColorScheme(dark: Boolean) = if (dark) {
    darkColorScheme(
        background          = bg,
        onBackground        = text,
        surface             = surface,
        surfaceVariant      = surfaceVar,
        onSurface           = text,
        onSurfaceVariant    = textMuted,
        primary             = accent,
        onPrimary           = accent900,
        primaryContainer    = accent900,
        onPrimaryContainer  = accent300,
        secondary           = neutral800,
        onSecondary         = text,
        secondaryContainer  = neutral900,
        onSecondaryContainer= neutral400,
        error               = negative,
        onError             = onError,
        errorContainer      = errorContainer,
        onErrorContainer    = onErrorContainer,
        outline             = neutral800,
        outlineVariant      = outlineVariant,
    )
} else {
    lightColorScheme(
        background          = bg,
        onBackground        = text,
        surface             = surface,
        surfaceVariant      = surfaceVar,
        onSurface           = text,
        onSurfaceVariant    = textMuted,
        primary             = accent,
        onPrimary           = Color.White,
        primaryContainer    = accent900,
        onPrimaryContainer  = accent800,
        secondary           = neutral800,
        onSecondary         = text,
        secondaryContainer  = neutral900,
        onSecondaryContainer= neutral700,
        error               = negative,
        onError             = onError,
        errorContainer      = errorContainer,
        onErrorContainer    = onErrorContainer,
        outline             = neutral700,
        outlineVariant      = outlineVariant,
    )
}
