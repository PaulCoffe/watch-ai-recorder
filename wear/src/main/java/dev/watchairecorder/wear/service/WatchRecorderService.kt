package dev.watchairecorder.wear.service

import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaRecorder
import android.os.Build
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import dev.watchairecorder.wear.R
import dev.watchairecorder.wear.SettingsActivity
import dev.watchairecorder.wear.WatchApp
import dev.watchairecorder.wear.haptics.HapticFeedbackHelper
import dev.watchairecorder.wear.protocol.AudioFormatSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.io.File
import java.util.UUID

class WatchRecorderService : LifecycleService() {

    private var mediaRecorder: MediaRecorder? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var activeSessionId: String? = null
    private var activeStartedAtMs: Long = 0L
    private var activeOutputFile: File? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        when (intent?.action) {
            ACTION_START -> startRecording()
            ACTION_STOP -> stopRecordingAndFinish()
            else -> {
                if (activeSessionId == null) {
                    stopSelf()
                }
            }
        }
        return START_NOT_STICKY
    }

    private fun startRecording() {
        if (activeSessionId != null) return

        val app = application as WatchApp
        app.ensureNotificationChannel()

        val sessionId = UUID.randomUUID().toString()
        val startedAtMs = System.currentTimeMillis()
        val outputFile = app.pendingStore.createActiveAudioFile(sessionId)

        try {
            ServiceCompat.startForeground(
                this,
                NOTIFICATION_ID,
                buildNotification(),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE,
            )

            acquireWakeLock()
            val recorder = createMediaRecorder().apply {
                setAudioSource(MediaRecorder.AudioSource.MIC)
                setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
                setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                setAudioChannels(AudioFormatSpec.CHANNELS)
                setAudioSamplingRate(AudioFormatSpec.SAMPLE_RATE_HZ)
                setAudioEncodingBitRate(AudioFormatSpec.BITRATE_BPS)
                setOutputFile(outputFile.absolutePath)
                prepare()
                start()
            }

            mediaRecorder = recorder
            activeSessionId = sessionId
            activeStartedAtMs = startedAtMs
            activeOutputFile = outputFile

            app.stateManager.markStarted(sessionId = sessionId, startedAtMs = startedAtMs)
            HapticFeedbackHelper.vibrateStart(this)

            lifecycleScope.launch(Dispatchers.IO) {
                app.dataLayerClient.sendStartCommand(
                    sessionId = sessionId,
                    startedAtMs = startedAtMs,
                    sampleRateHz = AudioFormatSpec.SAMPLE_RATE_HZ,
                )
            }
        } catch (e: Exception) {
            releaseRecorder()
            releaseWakeLock()
            outputFile.delete()
            app.stateManager.markStopped()
            app.stateManager.setError(e.message ?: "Failed to start recording")
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    private fun stopRecordingAndFinish() {
        val app = application as WatchApp
        val sessionId = activeSessionId
        val startedAtMs = activeStartedAtMs
        val outputFile = activeOutputFile

        if (sessionId == null || outputFile == null) {
            app.stateManager.markStopped()
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }

        val stoppedAtMs = System.currentTimeMillis()
        val stoppedCleanly = stopAndReleaseRecorder()
        releaseWakeLock()

        activeSessionId = null
        activeStartedAtMs = 0L
        activeOutputFile = null
        app.stateManager.markStopped()
        HapticFeedbackHelper.vibrateStop(this)

        if (stoppedCleanly) {
            val finalized = app.pendingStore.finalizeSession(
                sessionId = sessionId,
                activeFile = outputFile,
                startedAtMs = startedAtMs,
                stoppedAtMs = stoppedAtMs,
                sampleRateHz = AudioFormatSpec.SAMPLE_RATE_HZ,
            )
            if (finalized != null) {
                app.transferCoordinator.onRecordingStoppedAsync(
                    sessionId = sessionId,
                    startedAtMs = startedAtMs,
                    stoppedAtMs = stoppedAtMs,
                    sampleRateHz = AudioFormatSpec.SAMPLE_RATE_HZ,
                )
            }
        } else {
            outputFile.delete()
        }

        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun createMediaRecorder(): MediaRecorder =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            MediaRecorder(this)
        } else {
            @Suppress("DEPRECATION")
            MediaRecorder()
        }

    private fun stopAndReleaseRecorder(): Boolean {
        val recorder = mediaRecorder ?: return false
        mediaRecorder = null
        return try {
            recorder.stop()
            true
        } catch (_: RuntimeException) {
            false
        } finally {
            runCatching { recorder.reset() }
            runCatching { recorder.release() }
        }
    }

    private fun releaseRecorder() {
        val recorder = mediaRecorder ?: return
        mediaRecorder = null
        runCatching { recorder.reset() }
        runCatching { recorder.release() }
    }

    private fun acquireWakeLock() {
        val pm = getSystemService(PowerManager::class.java) ?: return
        if (wakeLock == null) {
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, WAKE_LOCK_TAG).apply {
                setReferenceCounted(false)
            }
        }
        if (wakeLock?.isHeld == false) {
            wakeLock?.acquire(MAX_WAKE_LOCK_MS)
        }
    }

    private fun releaseWakeLock() {
        runCatching {
            if (wakeLock?.isHeld == true) {
                wakeLock?.release()
            }
        }
        wakeLock = null
    }

    private fun buildNotification(): Notification {
        val openSettingsIntent = PendingIntent.getActivity(
            this,
            1,
            Intent(this, SettingsActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val stopPendingIntent = PendingIntent.getService(
            this,
            2,
            stopIntent(this),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        return NotificationCompat.Builder(this, WatchApp.CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_mic)
            .setContentTitle(getString(R.string.notification_title_recording))
            .setContentText(getString(R.string.notification_text_recording))
            .setOngoing(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setContentIntent(openSettingsIntent)
            .addAction(0, getString(R.string.action_stop), stopPendingIntent)
            .build()
    }

    override fun onDestroy() {
        if (activeSessionId != null) {
            stopRecordingAndFinish()
        } else {
            releaseRecorder()
            releaseWakeLock()
        }
        super.onDestroy()
    }

    companion object {
        const val ACTION_START = "dev.watchairecorder.wear.action.START_RECORDING"
        const val ACTION_STOP = "dev.watchairecorder.wear.action.STOP_RECORDING"

        private const val NOTIFICATION_ID = 1001
        private const val WAKE_LOCK_TAG = "watchairecorder:mic_wakelock"
        private const val MAX_WAKE_LOCK_MS = 4 * 60 * 60 * 1000L

        fun startIntent(context: Context): Intent =
            Intent(context, WatchRecorderService::class.java).setAction(ACTION_START)

        fun stopIntent(context: Context): Intent =
            Intent(context, WatchRecorderService::class.java).setAction(ACTION_STOP)
    }
}
