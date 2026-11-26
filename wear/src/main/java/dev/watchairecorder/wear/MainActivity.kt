package dev.watchairecorder.wear

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.core.content.ContextCompat
import dev.watchairecorder.wear.service.WatchRecorderService
import dev.watchairecorder.wear.state.ToggleAction

class MainActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handleQuickToggle()
        finish()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleQuickToggle()
        finish()
    }

    private fun handleQuickToggle() {
        val hasMicPermission = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED

        if (!hasMicPermission) {
            startActivity(
                Intent(this, SettingsActivity::class.java).apply {
                    putExtra(SettingsActivity.EXTRA_ONBOARDING, true)
                    flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
                },
            )
            return
        }

        val app = application as WatchApp
        when (app.stateManager.decideToggle(System.currentTimeMillis())) {
            ToggleAction.START -> {
                ContextCompat.startForegroundService(this, WatchRecorderService.startIntent(this))
            }
            ToggleAction.STOP -> {
                startService(WatchRecorderService.stopIntent(this))
            }
            ToggleAction.IGNORE_DEBOUNCE -> Unit
        }
    }
}
