package com.openvibes.texloft

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

val SerifFont = FontFamily(
    Font(R.font.source_serif_4_regular, FontWeight.Normal),
    Font(R.font.source_serif_4_semibold, FontWeight.SemiBold),
    Font(R.font.source_serif_4_bold, FontWeight.Bold),
)

val SansFont = FontFamily(
    Font(R.font.source_sans_3_regular, FontWeight.Normal),
    Font(R.font.source_sans_3_medium, FontWeight.Medium),
    Font(R.font.source_sans_3_semibold, FontWeight.SemiBold),
)

val MonoFont = FontFamily(
    Font(R.font.source_code_pro_regular, FontWeight.Normal),
    Font(R.font.source_code_pro_medium, FontWeight.Medium),
)

data class TexPalette(
    val isDark: Boolean,
    val ground: Color,
    val panel: Color,
    val panelAlt: Color,
    val line: Color,
    val ink: Color,
    val muted: Color,
    val accent: Color,
    val accentDim: Color,
    val onAccent: Color,
    val paper: Color,
    val paperInk: Color,
    val success: Color,
    val warning: Color,
    val error: Color,
    /** The boards documents stand on: face, lit top edge, the shade under them; and the line where sheets overlap. */
    val board: Color,
    val boardTop: Color,
    val boardShade: Color,
    val shadow: Color,
    val boardLine: Color,
    val syntax: LatexHighlightColors,
)

val DarkPalette = TexPalette(
    isDark = true,
    ground = Color(0xFF0B0E11),
    panel = Color(0xFF12161A),
    panelAlt = Color(0xFF191E23),
    line = Color(0xFF262D33),
    ink = Color(0xFFE8EDF0),
    muted = Color(0xFF8C979F),
    accent = Color(0xFF9ADCF0),
    accentDim = Color(0xFF22353E),
    onAccent = Color(0xFF0B0E11),
    paper = Color(0xFFF6F3EC),
    paperInk = Color(0xFF1A2026),
    success = Color(0xFF7FD69A),
    warning = Color(0xFFE9C46A),
    error = Color(0xFFF0776C),
    board = Color(0xFF1B2126),
    boardTop = Color(0xFF3A454E),
    boardShade = Color(0x6B000000),
    shadow = Color(0x590B0E11),
    boardLine = Color(0xFF262D33),
    syntax = LatexHighlightColors(
        text = Color(0xFFE8EDF0),
        comment = Color(0xFF7D8A94),
        command = Color(0xFF9ADCF0),
        env = Color(0xFF7FD69A),
        math = Color(0xFFE9C46A),
        brace = Color(0xFFA8B5BF),
    ),
)

val PaperPalette = TexPalette(
    isDark = false,
    ground = Color(0xFFF6F3EC),
    panel = Color(0xFFEEEAE0),
    panelAlt = Color(0xFFE4DFD3),
    line = Color(0xFFD0C9BA),
    ink = Color(0xFF171D22),
    muted = Color(0xFF5A656E),
    accent = Color(0xFF1A6B86),
    accentDim = Color(0xFFD6EBF2),
    onAccent = Color(0xFFF6F3EC),
    paper = Color(0xFFFFFDF8),
    paperInk = Color(0xFF171D22),
    success = Color(0xFF1D7440),
    warning = Color(0xFF96630E),
    error = Color(0xFFB5362D),
    board = Color(0xFFDDD5C5),
    boardTop = Color(0xFFFFFDF8),
    boardShade = Color(0x33463A22),
    shadow = Color(0x400B0E11),
    boardLine = Color(0xFFC9C0AE),
    syntax = LatexHighlightColors(
        text = Color(0xFF171D22),
        comment = Color(0xFF6B7780),
        command = Color(0xFF1A6B86),
        env = Color(0xFF1D7440),
        math = Color(0xFF96630E),
        brace = Color(0xFF5A656E),
    ),
)

val LocalPalette = staticCompositionLocalOf { DarkPalette }

val TexTypography = Typography(
    headlineMedium = TextStyle(
        fontFamily = SerifFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 24.sp,
        lineHeight = 30.sp,
    ),
    headlineSmall = TextStyle(
        fontFamily = SerifFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 20.sp,
        lineHeight = 26.sp,
    ),
    titleLarge = TextStyle(
        fontFamily = SerifFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 18.sp,
        lineHeight = 24.sp,
    ),
    titleMedium = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.SemiBold,
        fontSize = 15.sp,
        lineHeight = 21.sp,
    ),
    titleSmall = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Medium,
        fontSize = 14.sp,
        lineHeight = 19.sp,
    ),
    bodyLarge = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Normal,
        fontSize = 15.sp,
        lineHeight = 22.sp,
    ),
    bodyMedium = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Normal,
        fontSize = 14.sp,
        lineHeight = 20.sp,
    ),
    bodySmall = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Normal,
        fontSize = 12.sp,
        lineHeight = 17.sp,
    ),
    labelLarge = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Medium,
        fontSize = 13.sp,
        lineHeight = 18.sp,
    ),
    labelMedium = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Medium,
        fontSize = 12.sp,
        lineHeight = 16.sp,
    ),
    labelSmall = TextStyle(
        fontFamily = SansFont,
        fontWeight = FontWeight.Medium,
        fontSize = 11.sp,
        lineHeight = 14.sp,
    ),
)

val TexShapes = Shapes(
    extraSmall = RoundedCornerShape(4.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(8.dp),
    large = RoundedCornerShape(8.dp),
    extraLarge = RoundedCornerShape(8.dp),
)

@Composable
fun TexloftTheme(mode: String, content: @Composable () -> Unit) {
    val systemDark = isSystemInDarkTheme()
    val useDark = when (mode) {
        "paper" -> false
        "dark" -> true
        else -> systemDark
    }
    val palette = if (useDark) DarkPalette else PaperPalette
    val colors = if (useDark) {
        darkColorScheme(
            primary = palette.accent,
            onPrimary = palette.onAccent,
            primaryContainer = palette.accentDim,
            onPrimaryContainer = palette.accent,
            secondary = palette.muted,
            onSecondary = palette.ground,
            secondaryContainer = palette.panelAlt,
            onSecondaryContainer = palette.ink,
            background = palette.ground,
            onBackground = palette.ink,
            surface = palette.panel,
            onSurface = palette.ink,
            surfaceVariant = palette.panelAlt,
            onSurfaceVariant = palette.muted,
            outline = palette.line,
            outlineVariant = palette.line,
            surfaceContainerLowest = palette.ground,
            surfaceContainerLow = palette.panel,
            surfaceContainer = palette.panel,
            surfaceContainerHigh = palette.panelAlt,
            surfaceContainerHighest = palette.panelAlt,
            inverseSurface = palette.panelAlt,
            inverseOnSurface = palette.ink,
            inversePrimary = palette.accent,
            error = palette.error,
            onError = palette.ground,
        )
    } else {
        lightColorScheme(
            primary = palette.accent,
            onPrimary = palette.onAccent,
            primaryContainer = palette.accentDim,
            onPrimaryContainer = palette.accent,
            secondary = palette.muted,
            onSecondary = palette.ground,
            secondaryContainer = palette.panelAlt,
            onSecondaryContainer = palette.ink,
            background = palette.ground,
            onBackground = palette.ink,
            surface = palette.panel,
            onSurface = palette.ink,
            surfaceVariant = palette.panelAlt,
            onSurfaceVariant = palette.muted,
            outline = palette.line,
            outlineVariant = palette.line,
            surfaceContainerLowest = palette.ground,
            surfaceContainerLow = palette.panel,
            surfaceContainer = palette.panel,
            surfaceContainerHigh = palette.panelAlt,
            surfaceContainerHighest = palette.panelAlt,
            inverseSurface = palette.panelAlt,
            inverseOnSurface = palette.ink,
            inversePrimary = palette.accent,
            error = palette.error,
            onError = palette.ground,
        )
    }

    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as? Activity)?.window
            if (window != null) {
                WindowCompat.getInsetsController(window, view).apply {
                    isAppearanceLightStatusBars = !useDark
                    isAppearanceLightNavigationBars = !useDark
                }
            }
        }
    }

    CompositionLocalProvider(LocalPalette provides palette) {
        MaterialTheme(
            colorScheme = colors,
            typography = TexTypography,
            shapes = TexShapes,
            content = content,
        )
    }
}
