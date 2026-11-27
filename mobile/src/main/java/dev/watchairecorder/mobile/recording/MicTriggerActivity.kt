package dev.watchairecorder.mobile.recording

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import dev.watchairecorder.mobile.WatchAiApp
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.data.settings.RecordingMode
import dev.watchairecorder.mobile.sensors.AndroidSensorSampler
import dev.watchairecorder.mobile.sensors.SensorPocketDetector
import dev.watchairecorder.mobile.wear.AckPayload
import dev.watchairecorder.mobile.wear.WearAckSender
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Transparent short-lived Activity used to obtain Android 15/16 foreground exemption
 * (via SYSTEM_ALERT_WINDOW) before launching PhoneRecorderService with microphone FGS type.
 * Evaluates 3-sensor pocket vs. face-down-on-table heuristic and finishes immediately.
 */
class MicTriggerActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            overrideActivityTransition(OVERRIDE_TRANSITION_OPEN, 0, 0)
            overrideActivityTransition(OVERRIDE_TRANSITION_CLOSE, 0, 0)
        } else {
            @Suppress("DEPRECATION")
            overridePendingTransition(0, 0)
        }

        val sessionId = intent.getStringExtra(EXTRA_SESSION_ID)
        if (sessionId.isNullOrBlank()) {
            finish()
            return
        }
        val startedAtMs = intent.getLongExtra(EXTRA_STARTED_AT_MS, System.currentTimeMillis())
        val modeWire = intent.getStringExtra(EXTRA_RECORDING_MODE)
        val recordingMode = RecordingMode.fromWireValue(modeWire)
        val sourceNodeId = intent.getStringExtra(EXTRA_SOURCE_NODE_ID)

        lifecycleScope.launch {
            val hasMicPermission = ContextCompat.checkSelfPermission(
                this@MicTriggerActivity,
                Manifest.permission.RECORD_AUDIO,
            ) == PackageManager.PERMISSION_GRANTED

            if (!hasMicPermission) {
                withContext(Dispatchers.IO) {
                    WearAckSender.sendAck(
                        context = applicationContext,
                        nodeId = sourceNodeId,
                        ack = AckPayload(
                            sessionId = sessionId,
                            ackFor = "start",
                            status = "error",
                            phoneRecording = false,
                            inPocket = false,
                            errorMessage = "Нет разрешения на микрофон (RECORD_AUDIO)",
                        ),
                    )
                }
                finish()
                return@launch
            }

            val snapshot = AndroidSensorSampler(this@MicTriggerActivity).sample(timeoutMs = 400L)
            val evaluation = SensorPocketDetector.evaluate(snapshot)
            val shouldRecordPhone = evaluation.shouldRecordPhone(recordingMode)

            withContext(Dispatchers.IO) {
                val dao = (application as WatchAiApp).database.recordingDao()
                val existing = dao.getSession(sessionId)
                val now = System.currentTimeMillis()
                dao.upsertSession(
                    (existing ?: SessionEntity(
                        sessionId = sessionId,
                        startedAtMs = startedAtMs,
                        createdAtMs = now,
                    )).copy(
                        sourceType = if (shouldRecordPhone) "duet" else "watch_only",
                        status = "recording",
                        recordingMode = recordingMode.wireValue,
                        inPocket = evaluation.inPocket,
                        isFlatFaceDown = evaluation.isFlatFaceDown,
                        lux = snapshot.lux,
                        proximityCm = snapshot.proximityCm,
                        accelZ = snapshot.accelZ,
                        updatedAtMs = now,
                    ),
                )
            }

            if (shouldRecordPhone) {
                val serviceIntent = PhoneRecorderService.startIntent(
                    context = this@MicTriggerActivity,
                    sessionId = sessionId,
                    startedAtMs = startedAtMs,
                    standalonePhone = false,
                )
                ContextCompat.startForegroundService(this@MicTriggerActivity, serviceIntent)
                withContext(Dispatchers.IO) {
                    WearAckSender.sendAck(
                        context = applicationContext,
                        nodeId = sourceNodeId,
                        ack = AckPayload(
                            sessionId = sessionId,
                            ackFor = "start",
                            status = "ok",
                            phoneRecording = true,
                            inPocket = evaluation.inPocket,
                        ),
                    )
                }
            } else {
                withContext(Dispatchers.IO) {
                    WearAckSender.sendAck(
                        context = applicationContext,
                        nodeId = sourceNodeId,
                        ack = AckPayload(
                            sessionId = sessionId,
                            ackFor = "start",
                            status = if (recordingMode == RecordingMode.WATCH_ONLY) {
                                "skipped_watch_only_mode"
                            } else {
                                "skipped_in_pocket"
                            },
                            phoneRecording = false,
                            inPocket = evaluation.inPocket,
                        ),
                    )
                }
            }

            finish()
        }
    }

    companion object {
        private const val EXTRA_SESSION_ID = "extra_session_id"
        private const val EXTRA_STARTED_AT_MS = "extra_started_at_ms"
        private const val EXTRA_RECORDING_MODE = "extra_recording_mode"
        private const val EXTRA_SOURCE_NODE_ID = "extra_source_node_id"

        fun createIntent(
            context: Context,
            sessionId: String,
            startedAtMs: Long,
            recordingMode: RecordingMode,
            sourceNodeId: String?,
        ): Intent = Intent(context, MicTriggerActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION)
            putExtra(EXTRA_SESSION_ID, sessionId)
            putExtra(EXTRA_STARTED_AT_MS, startedAtMs)
            putExtra(EXTRA_RECORDING_MODE, recordingMode.wireValue)
            putExtra(EXTRA_SOURCE_NODE_ID, sourceNodeId)
        }
    }
}
