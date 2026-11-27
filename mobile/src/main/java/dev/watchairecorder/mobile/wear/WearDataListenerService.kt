package dev.watchairecorder.mobile.wear

import android.content.Intent
import android.provider.Settings
import android.util.Log
import androidx.core.content.ContextCompat
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import dev.watchairecorder.mobile.WatchAiApp
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.data.settings.RecordingMode
import dev.watchairecorder.mobile.recording.MicTriggerActivity
import dev.watchairecorder.mobile.recording.PhoneRecorderService
import dev.watchairecorder.mobile.workers.UploadWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import java.io.File

class WearDataListenerService : WearableListenerService() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onMessageReceived(messageEvent: MessageEvent) {
        when (messageEvent.path) {
            WatchPaths.CMD_START -> handleStartCommand(messageEvent)
            WatchPaths.CMD_STOP -> handleStopCommand(messageEvent)
            else -> super.onMessageReceived(messageEvent)
        }
    }

    override fun onChannelOpened(channel: ChannelClient.Channel) {
        if (channel.path != WatchPaths.AUDIO_TRANSFER) {
            super.onChannelOpened(channel)
            return
        }
        serviceScope.launch {
            receiveAudioChannel(channel)
        }
    }

    private fun handleStartCommand(event: MessageEvent) {
        val payload = runCatching {
            WatchJson.decodeFromString(
                WatchCommandPayload.serializer(),
                event.data.decodeToString(),
            )
        }.getOrElse { err ->
            Log.e(TAG, "Invalid start payload: ${err.message}")
            return
        }
        if (!payload.sessionId.matches(SESSION_ID_REGEX)) {
            Log.w(TAG, "Rejected unsafe start session_id: ${payload.sessionId}")
            return
        }

        serviceScope.launch {
            val app = application as WatchAiApp
            val settings = app.settingsRepository.settings.first()
            val dao = app.database.recordingDao()
            val now = System.currentTimeMillis()

            dao.upsertSession(
                SessionEntity(
                    sessionId = payload.sessionId,
                    startedAtMs = payload.startedAtMs,
                    sourceType = if (settings.recordingMode == RecordingMode.WATCH_ONLY) "watch_only" else "duet",
                    status = "recording",
                    syncStatus = "local",
                    recordingMode = settings.recordingMode.wireValue,
                    createdAtMs = now,
                    updatedAtMs = now,
                ),
            )

            if (settings.recordingMode == RecordingMode.WATCH_ONLY) {
                WearAckSender.sendAck(
                    context = applicationContext,
                    nodeId = event.sourceNodeId,
                    ack = AckPayload(
                        sessionId = payload.sessionId,
                        ackFor = "start",
                        status = "skipped_watch_only_mode",
                        phoneRecording = false,
                        inPocket = false,
                    ),
                )
                return@launch
            }

            val launched = runCatching {
                val triggerIntent = MicTriggerActivity.createIntent(
                    context = applicationContext,
                    sessionId = payload.sessionId,
                    startedAtMs = payload.startedAtMs,
                    recordingMode = settings.recordingMode,
                    sourceNodeId = event.sourceNodeId,
                )
                startActivity(triggerIntent)
            }.isSuccess

            if (!launched) {
                val canOverlay = Settings.canDrawOverlays(applicationContext)
                Log.w(TAG, "MicTriggerActivity launch failed (canDrawOverlays=$canOverlay)")
                val fallbackStarted = runCatching {
                    ContextCompat.startForegroundService(
                        applicationContext,
                        PhoneRecorderService.startIntent(
                            context = applicationContext,
                            sessionId = payload.sessionId,
                            startedAtMs = payload.startedAtMs,
                            standalonePhone = false,
                        ),
                    )
                }.isSuccess

                WearAckSender.sendAck(
                    context = applicationContext,
                    nodeId = event.sourceNodeId,
                    ack = AckPayload(
                        sessionId = payload.sessionId,
                        ackFor = "start",
                        status = if (fallbackStarted) "ok" else "error",
                        phoneRecording = fallbackStarted,
                        inPocket = false,
                        errorMessage = if (fallbackStarted) null else "Выдайте разрешение «Поверх других окон» для фонового дуэта",
                    ),
                )
            }
        }
    }

    private fun handleStopCommand(event: MessageEvent) {
        val payload = runCatching {
            WatchJson.decodeFromString(
                WatchCommandPayload.serializer(),
                event.data.decodeToString(),
            )
        }.getOrElse { err ->
            Log.e(TAG, "Invalid stop payload: ${err.message}")
            return
        }

        val stoppedAtMs = payload.stoppedAtMs ?: System.currentTimeMillis()
        runCatching {
            startService(
                PhoneRecorderService.stopIntent(
                    context = applicationContext,
                    sessionId = payload.sessionId,
                    stoppedAtMs = stoppedAtMs,
                ),
            )
        }

        serviceScope.launch {
            val dao = (application as WatchAiApp).database.recordingDao()
            val existing = dao.getSession(payload.sessionId)
            if (existing != null) {
                val durationSec = ((stoppedAtMs - existing.startedAtMs).coerceAtLeast(0L)) / 1000.0
                dao.upsertSession(
                    existing.copy(
                        stoppedAtMs = stoppedAtMs,
                        durationSec = durationSec,
                        updatedAtMs = System.currentTimeMillis(),
                    ),
                )
            }

            WearAckSender.sendAck(
                context = applicationContext,
                nodeId = event.sourceNodeId,
                ack = AckPayload(
                    sessionId = payload.sessionId,
                    ackFor = "stop",
                    status = "ok",
                    phoneRecording = false,
                ),
            )
        }
    }

    private suspend fun receiveAudioChannel(channel: ChannelClient.Channel) {
        val channelClient = Wearable.getChannelClient(applicationContext)
        val recordingsDir = File(filesDir, "recordings").apply { mkdirs() }
        val tempFile = File(recordingsDir, "incoming_${System.currentTimeMillis()}.tmp")

        try {
            val inputStream = channelClient.getInputStream(channel).await()
            val result = inputStream.use { stream ->
                DataLayerFraming.readFramedStream(stream, tempFile)
            }
            val header = result.header
            if (!header.sessionId.matches(SESSION_ID_REGEX)) {
                throw IllegalArgumentException("Unsafe session_id in transfer header: ${header.sessionId}")
            }
            val finalFile = File(recordingsDir, "${header.sessionId}_watch.m4a")
            if (finalFile.exists()) {
                finalFile.delete()
            }
            if (!tempFile.renameTo(finalFile)) {
                tempFile.copyTo(finalFile, overwrite = true)
                tempFile.delete()
            }

            val dao = (application as WatchAiApp).database.recordingDao()
            val existing = dao.getSession(header.sessionId)
            val now = System.currentTimeMillis()
            val stoppedAt = header.stoppedAtMs ?: existing?.stoppedAtMs
            val durationSec = when {
                header.durationMs > 0L -> header.durationMs / 1000.0
                stoppedAt != null -> ((stoppedAt - header.startedAtMs).coerceAtLeast(0L)) / 1000.0
                else -> existing?.durationSec ?: 0.0
            }

            val hasPhoneAudio = !existing?.phoneAudioPath.isNullOrBlank() &&
                File(existing!!.phoneAudioPath!!).exists()
            val sourceType = if (hasPhoneAudio) "duet" else "watch_only"

            dao.upsertSession(
                (existing ?: SessionEntity(
                    sessionId = header.sessionId,
                    startedAtMs = header.startedAtMs,
                    createdAtMs = now,
                )).copy(
                    startedAtMs = header.startedAtMs,
                    stoppedAtMs = stoppedAt,
                    durationSec = durationSec,
                    sourceType = sourceType,
                    watchAudioPath = finalFile.absolutePath,
                    selectedTrack = if (hasPhoneAudio && existing?.inPocket == false) "mix" else "watch",
                    status = "pending_upload",
                    syncStatus = "pending_upload",
                    errorMessage = null,
                    updatedAtMs = now,
                ),
            )

            WearAckSender.sendAck(
                context = applicationContext,
                nodeId = channel.nodeId,
                ack = AckPayload(
                    sessionId = header.sessionId,
                    ackFor = "transfer",
                    status = "ok",
                    phoneRecording = false,
                    inPocket = existing?.inPocket ?: false,
                ),
            )

            UploadWorker.enqueue(applicationContext, header.sessionId)
        } catch (e: Exception) {
            Log.e(TAG, "Failed receiving Watch audio channel: ${e.message}", e)
            tempFile.delete()
        } finally {
            runCatching { channelClient.close(channel).await() }
        }
    }

    override fun onDestroy() {
        serviceScope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "WearDataListenerService"
        private val SESSION_ID_REGEX = Regex("^[A-Za-z0-9_-]{1,64}$")
    }
}
