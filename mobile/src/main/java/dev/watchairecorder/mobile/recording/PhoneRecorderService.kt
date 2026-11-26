package dev.watchairecorder.mobile.recording

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaRecorder
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import dev.watchairecorder.mobile.R
import dev.watchairecorder.mobile.WatchAiApp
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.ui.MainActivity
import dev.watchairecorder.mobile.workers.UploadWorker
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

class PhoneRecorderService : LifecycleService() {

    private var mediaRecorder: MediaRecorder? = null
    private var currentSessionId: String? = null
    private var currentStartedAtMs: Long = 0L
    private var currentOutputFile: File? = null
    private var isStandalonePhone: Boolean = false

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        when (intent?.action) {
            ACTION_START -> {
                val sessionId = intent.getStringExtra(EXTRA_SESSION_ID) ?: return START_NOT_STICKY
                val startedAtMs = intent.getLongExtra(EXTRA_STARTED_AT_MS, System.currentTimeMillis())
                val standalone = intent.getBooleanExtra(EXTRA_STANDALONE_PHONE, false)
                startRecording(sessionId, startedAtMs, standalone)
            }
            ACTION_STOP -> {
                val requestedSessionId = intent.getStringExtra(EXTRA_SESSION_ID)
                val stoppedAtMs = intent.getLongExtra(EXTRA_STOPPED_AT_MS, System.currentTimeMillis())
                if (requestedSessionId == null || requestedSessionId == currentSessionId) {
                    stopRecording(stoppedAtMs)
                }
            }
        }
        return START_NOT_STICKY
    }

    private fun startRecording(
        sessionId: String,
        startedAtMs: Long,
        standalone: Boolean,
    ) {
        if (currentSessionId == sessionId && mediaRecorder != null) {
            return
        }
        if (mediaRecorder != null) {
            stopRecorderSafely()
        }

        ensureNotificationChannel()
        val notification = buildNotification(standalone)
        try {
            ServiceCompat.startForeground(
                this,
                NOTIFICATION_ID,
                notification,
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                } else {
                    0
                },
            )
        } catch (e: Exception) {
            Log.e(TAG, "Cannot enter foreground microphone service", e)
            stopSelf()
            return
        }

        val recordingsDir = File(filesDir, "recordings").apply { mkdirs() }
        val outputFile = File(recordingsDir, "${sessionId}_phone.m4a")

        val recorder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            MediaRecorder(this)
        } else {
            @Suppress("DEPRECATION")
            MediaRecorder()
        }

        try {
            recorder.apply {
                setAudioSource(MediaRecorder.AudioSource.MIC)
                setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
                setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                setAudioSamplingRate(PHONE_SAMPLE_RATE)
                setAudioChannels(1)
                setAudioEncodingBitRate(PHONE_BITRATE)
                setOutputFile(outputFile.absolutePath)
                prepare()
                start()
            }
            mediaRecorder = recorder
            currentSessionId = sessionId
            currentStartedAtMs = startedAtMs
            currentOutputFile = outputFile
            isStandalonePhone = standalone

            RecordingStateHolder.setRecording(
                ActiveRecordingState(
                    sessionId = sessionId,
                    startedAtMs = startedAtMs,
                    isStandalonePhone = standalone,
                ),
            )

            lifecycleScope.launch(Dispatchers.IO) {
                val dao = (application as WatchAiApp).database.recordingDao()
                val existing = dao.getSession(sessionId)
                val now = System.currentTimeMillis()
                dao.upsertSession(
                    (existing ?: SessionEntity(
                        sessionId = sessionId,
                        startedAtMs = startedAtMs,
                        sourceType = if (standalone) "phone_only" else "duet",
                        status = "recording",
                        syncStatus = "local",
                        createdAtMs = now,
                    )).copy(
                        sourceType = if (standalone) "phone_only" else existing?.sourceType ?: "duet",
                        status = "recording",
                        updatedAtMs = now,
                    ),
                )
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to start MediaRecorder for $sessionId", e)
            runCatching { recorder.release() }
            outputFile.delete()
            RecordingStateHolder.setRecording(null)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    private fun stopRecording(stoppedAtMs: Long) {
        val sessionId = currentSessionId
        val startedAtMs = currentStartedAtMs
        val outputFile = currentOutputFile
        val standalone = isStandalonePhone

        val validAudio = stopRecorderSafely() && outputFile != null && outputFile.exists() && outputFile.length() > 0L
        if (!validAudio) {
            outputFile?.delete()
        }

        currentSessionId = null
        currentOutputFile = null
        RecordingStateHolder.setRecording(null)

        lifecycleScope.launch(Dispatchers.IO) {
            if (sessionId != null) {
                val dao = (application as WatchAiApp).database.recordingDao()
                val existing = dao.getSession(sessionId)
                val now = System.currentTimeMillis()
                val durationSec = ((stoppedAtMs - startedAtMs).coerceAtLeast(0L)) / 1000.0
                val updated = (existing ?: SessionEntity(
                    sessionId = sessionId,
                    startedAtMs = startedAtMs,
                    sourceType = if (standalone) "phone_only" else "duet",
                    createdAtMs = now,
                )).copy(
                    stoppedAtMs = existing?.stoppedAtMs ?: stoppedAtMs,
                    durationSec = if ((existing?.durationSec ?: 0.0) > 0.0) existing!!.durationSec else durationSec,
                    phoneAudioPath = if (validAudio) outputFile?.absolutePath else existing?.phoneAudioPath,
                    sourceType = when {
                        standalone -> "phone_only"
                        existing?.watchAudioPath != null && validAudio -> "duet"
                        else -> existing?.sourceType ?: "duet"
                    },
                    status = if (standalone && validAudio) "pending_upload" else existing?.status ?: "recording",
                    syncStatus = if (standalone && validAudio) "pending_upload" else existing?.syncStatus ?: "local",
                    updatedAtMs = now,
                )
                dao.upsertSession(updated)

                if (standalone && validAudio) {
                    UploadWorker.enqueue(applicationContext, sessionId)
                }
            }
            withContext(Dispatchers.Main) {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
    }

    private fun stopRecorderSafely(): Boolean {
        val recorder = mediaRecorder ?: return false
        mediaRecorder = null
        return try {
            recorder.stop()
            true
        } catch (e: RuntimeException) {
            Log.w(TAG, "MediaRecorder stop threw (possibly short clip): ${e.message}")
            false
        } finally {
            runCatching { recorder.reset() }
            runCatching { recorder.release() }
        }
    }

    override fun onDestroy() {
        stopRecorderSafely()
        RecordingStateHolder.setRecording(null)
        super.onDestroy()
    }

    private fun ensureNotificationChannel() {
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.recording_notification_channel_name),
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = getString(R.string.recording_notification_channel_desc)
            setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }

    private fun buildNotification(standalone: Boolean): Notification {
        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val stopIntent = PendingIntent.getService(
            this,
            1,
            stopIntent(this, currentSessionId),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        val title = if (standalone) {
            "Phone Recording Active"
        } else {
            "Duet Recording Active"
        }
        val text = if (standalone) {
            "Capturing phone microphone (48 kHz AAC)"
        } else {
            "Recording companion track alongside watch"
        }

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(title)
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(android.R.drawable.ic_media_pause, "Stop", stopIntent)
            .build()
    }

    companion object {
        private const val TAG = "PhoneRecorderService"
        const val CHANNEL_ID = "recording_channel"
        private const val NOTIFICATION_ID = 4101
        private const val PHONE_SAMPLE_RATE = 48000
        private const val PHONE_BITRATE = 96000

        const val ACTION_START = "dev.watchairecorder.mobile.action.START_RECORDING"
        const val ACTION_STOP = "dev.watchairecorder.mobile.action.STOP_RECORDING"
        const val EXTRA_SESSION_ID = "extra_session_id"
        const val EXTRA_STARTED_AT_MS = "extra_started_at_ms"
        const val EXTRA_STOPPED_AT_MS = "extra_stopped_at_ms"
        const val EXTRA_STANDALONE_PHONE = "extra_standalone_phone"

        fun startIntent(
            context: Context,
            sessionId: String,
            startedAtMs: Long,
            standalonePhone: Boolean = false,
        ): Intent = Intent(context, PhoneRecorderService::class.java).apply {
            action = ACTION_START
            putExtra(EXTRA_SESSION_ID, sessionId)
            putExtra(EXTRA_STARTED_AT_MS, startedAtMs)
            putExtra(EXTRA_STANDALONE_PHONE, standalonePhone)
        }

        fun stopIntent(
            context: Context,
            sessionId: String? = null,
            stoppedAtMs: Long = System.currentTimeMillis(),
        ): Intent = Intent(context, PhoneRecorderService::class.java).apply {
            action = ACTION_STOP
            if (sessionId != null) {
                putExtra(EXTRA_SESSION_ID, sessionId)
            }
            putExtra(EXTRA_STOPPED_AT_MS, stoppedAtMs)
        }
    }
}
