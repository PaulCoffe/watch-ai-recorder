package dev.watchairecorder.wear

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.core.content.ContextCompat
import androidx.wear.compose.material.MaterialTheme
import dev.watchairecorder.wear.ui.SettingsScreen

class SettingsActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as WatchApp
        val needsOnboarding = intent.getBooleanExtra(EXTRA_ONBOARDING, false) ||
            !hasRequiredMicPermission()

        setContent {
            MaterialTheme {
                SettingsScreen(
                    app = app,
                    initialOnboardingHighlight = needsOnboarding,
                )
            }
        }
    }

    private fun hasRequiredMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED

    companion object {
        const val EXTRA_ONBOARDING = "extra_onboarding"

        fun requiredPermissions(): Array<String> = buildList {
            add(Manifest.permission.RECORD_AUDIO)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }.toTypedArray()
    }
}
