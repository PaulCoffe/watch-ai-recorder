package dev.watchairecorder.mobile.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext

private val LightColors = lightColorScheme(
    primary = Color(0xFF00639B),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFCFE5FF),
    onPrimaryContainer = Color(0xFF001D33),
    secondary = Color(0xFF4F6070),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFD2E4F7),
    onSecondaryContainer = Color(0xFF0B1D2B),
    tertiary = Color(0xFF006B5B),
    error = Color(0xFFBA1A1A),
    surface = Color(0xFFF8F9FC),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFF98CBFF),
    onPrimary = Color(0xFF003353),
    primaryContainer = Color(0xFF004A76),
    onPrimaryContainer = Color(0xFFCFE5FF),
    secondary = Color(0xFFB6C8DA),
    onSecondary = Color(0xFF213241),
    secondaryContainer = Color(0xFF374858),
    onSecondaryContainer = Color(0xFFD2E4F7),
    tertiary = Color(0xFF69DBC4),
    error = Color(0xFFFFB4AB),
    surface = Color(0xFF111418),
)

@Composable
fun WatchAiTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    val colorScheme = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            val context = LocalContext.current
            if (darkTheme) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        }
        darkTheme -> DarkColors
        else -> LightColors
    }

    MaterialTheme(
        colorScheme = colorScheme,
        content = content,
    )
}
