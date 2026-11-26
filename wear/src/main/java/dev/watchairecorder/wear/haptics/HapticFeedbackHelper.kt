package dev.watchairecorder.wear.haptics

import android.content.Context
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager

object HapticFeedbackHelper {

    fun vibrateStart(context: Context) {
        vibrate(
            context = context,
            effect = VibrationEffect.createOneShot(60L, VibrationEffect.DEFAULT_AMPLITUDE),
        )
    }

    fun vibrateStop(context: Context) {
        val timings = longArrayOf(0L, 60L, 90L, 60L)
        val amplitudes = intArrayOf(0, 255, 0, 255)
        vibrate(
            context = context,
            effect = VibrationEffect.createWaveform(timings, amplitudes, -1),
        )
    }

    private fun vibrate(context: Context, effect: VibrationEffect) {
        runCatching {
            val vibrator: Vibrator? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                context.getSystemService(VibratorManager::class.java)?.defaultVibrator
            } else {
                @Suppress("DEPRECATION")
                context.getSystemService(Vibrator::class.java)
            }
            if (vibrator?.hasVibrator() == true) {
                vibrator.vibrate(effect)
            }
        }
    }
}
