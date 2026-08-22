package ai.arunsharma.finance.shared.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.runtime.Composable
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

@Composable
fun finosTypography() = Typography(
    // Large display — net worth hero, screen titles
    displayLarge = TextStyle(
        fontFamily = FinOSFonts.Display,
        fontWeight = FontWeight.SemiBold,
        fontSize = 36.sp,
        lineHeight = 42.sp,
        letterSpacing = (-0.5).sp,
    ),
    // Below displayLarge — not otherwise used explicitly, but filled in (not left to the
    // Typography() constructor's system-Roboto default) so any M3 default component slot
    // that happens to reach for it still renders in-brand.
    displayMedium = TextStyle(
        fontFamily = FinOSFonts.Display,
        fontWeight = FontWeight.SemiBold,
        fontSize = 32.sp,
        lineHeight = 38.sp,
        letterSpacing = (-0.4).sp,
    ),
    displaySmall = TextStyle(
        fontFamily = FinOSFonts.Display,
        fontWeight = FontWeight.SemiBold,
        fontSize = 28.sp,
        lineHeight = 34.sp,
        letterSpacing = (-0.4).sp,
    ),
    // DatePicker's large date headline and similar big-but-not-hero M3 defaults.
    headlineLarge = TextStyle(
        fontFamily = FinOSFonts.Display,
        fontWeight = FontWeight.SemiBold,
        fontSize = 28.sp,
        lineHeight = 34.sp,
        letterSpacing = (-0.4).sp,
    ),
    // Screen h1 — "Dashboard", "Transactions"
    headlineMedium = TextStyle(
        fontFamily = FinOSFonts.Display,
        fontWeight = FontWeight.SemiBold,
        fontSize = 23.sp,
        lineHeight = 29.sp,
        letterSpacing = (-0.3).sp,
    ),
    // AlertDialog's default title slot — smaller than a screen h1, still display family
    // so a confirm dialog doesn't suddenly switch to system Roboto mid-app.
    headlineSmall = TextStyle(
        fontFamily = FinOSFonts.Display,
        fontWeight = FontWeight.SemiBold,
        fontSize = 20.sp,
        lineHeight = 26.sp,
        letterSpacing = (-0.2).sp,
    ),
    // Prominent KPI figures (e.g. spend/income totals, transaction amounts)
    titleLarge = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Bold,
        fontSize = 24.sp,
        lineHeight = 30.sp,
        letterSpacing = (-0.2).sp,
    ),
    // Card section titles
    titleMedium = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.SemiBold,
        fontSize = 16.sp,
        lineHeight = 22.sp,
        letterSpacing = (-0.1).sp,
    ),
    titleSmall = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Medium,
        fontSize = 14.sp,
        lineHeight = 20.sp,
        letterSpacing = 0.sp,
    ),
    // Primary body — transaction descriptions, row labels
    bodyMedium = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Normal,
        fontSize = 16.sp,
        lineHeight = 22.sp,
        letterSpacing = 0.sp,
    ),
    // OutlinedTextField's unfocused label + a few other M3 defaults reach for this —
    // kept visually identical to bodyMedium (same family/weight), just the M3-standard
    // larger size, so text fields don't dip into system Roboto when unfocused.
    bodyLarge = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Normal,
        fontSize = 17.sp,
        lineHeight = 24.sp,
        letterSpacing = 0.sp,
    ),
    bodySmall = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Normal,
        fontSize = 13.sp,
        lineHeight = 18.sp,
        letterSpacing = 0.sp,
    ),
    // Material3's default text style for Button/OutlinedButton/TextButton/Tab/Chip
    // labels — NOT a KPI style (that's titleLarge, the one actually used explicitly
    // for KPI figures in SpendScreen/FinStatTile). This used to be repurposed as a
    // 24sp-bold "KPI numbers" style that nothing referenced by name, which meant every
    // default-styled button/tab in the app rendered its label at 24sp bold instead of
    // a normal button size — matches web's Button (`text-sm font-medium` = 14px/500).
    labelLarge = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Medium,
        fontSize = 14.sp,
        lineHeight = 20.sp,
        letterSpacing = 0.1.sp,
    ),
    // Section eyebrow labels — "Net Worth", "Account", "SMS Webhook Token"
    labelMedium = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Medium,
        fontSize = 13.sp,
        lineHeight = 17.sp,
        letterSpacing = 0.02.sp,
    ),
    // Tags, dates, captions
    labelSmall = TextStyle(
        fontFamily = FinOSFonts.Sans,
        fontWeight = FontWeight.Medium,
        fontSize = 12.sp,
        lineHeight = 15.sp,
        letterSpacing = 0.04.sp,
    ),
)
