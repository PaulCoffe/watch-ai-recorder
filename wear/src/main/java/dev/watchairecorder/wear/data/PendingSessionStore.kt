package dev.watchairecorder.wear.data

import android.content.Context
import dev.watchairecorder.wear.protocol.AudioFormatSpec
import dev.watchairecorder.wear.protocol.AudioTransferFraming
import dev.watchairecorder.wear.protocol.AudioTransferHeader
import dev.watchairecorder.wear.protocol.ProtocolJson
import dev.watchairecorder.wear.state.RecordingStateManager
import java.io.File

data class PendingSession(
    val header: AudioTransferHeader,
    val audioFile: File,
    val headerFile: File,
)

class PendingSessionStore(
    private val context: Context,
    private val stateManager: RecordingStateManager,
) {
    private val activeDir: File
        get() = File(context.filesDir, "recording_active").apply { mkdirs() }

    private val pendingDir: File
        get() = File(context.filesDir, "pending_uploads").apply { mkdirs() }

    fun createActiveAudioFile(sessionId: String): File =
        File(activeDir, "$sessionId.m4a")

    fun finalizeSession(
        sessionId: String,
        activeFile: File,
        startedAtMs: Long,
        stoppedAtMs: Long,
        sampleRateHz: Int = AudioFormatSpec.SAMPLE_RATE_HZ,
    ): PendingSession? {
        if (!activeFile.exists() || activeFile.length() <= 0L) {
            activeFile.delete()
            refreshPendingCount()
            return null
        }

        val targetAudio = File(pendingDir, "$sessionId.m4a")
        if (!activeFile.renameTo(targetAudio)) {
            activeFile.copyTo(targetAudio, overwrite = true)
            activeFile.delete()
        }

        val sizeBytes = targetAudio.length()
        val sha256 = AudioTransferFraming.computeSha256(targetAudio)
        val durationMs = (stoppedAtMs - startedAtMs).coerceAtLeast(0L)

        val header = AudioTransferHeader(
            sessionId = sessionId,
            startedAtMs = startedAtMs,
            stoppedAtMs = stoppedAtMs,
            source = "watch",
            watchSampleRate = sampleRateHz,
            durationMs = durationMs,
            codec = AudioFormatSpec.CODEC_TAG,
            fileSizeBytes = sizeBytes,
            sha256 = sha256,
        )

        val headerFile = File(pendingDir, "$sessionId.json")
        headerFile.writeText(
            ProtocolJson.encodeToString(AudioTransferHeader.serializer(), header),
            Charsets.UTF_8,
        )

        refreshPendingCount()
        return PendingSession(header = header, audioFile = targetAudio, headerFile = headerFile)
    }

    fun listPending(): List<PendingSession> {
        val headers = pendingDir.listFiles { file -> file.extension == "json" }.orEmpty()
        return headers.mapNotNull { headerFile ->
            runCatching {
                val header = ProtocolJson.decodeFromString(
                    AudioTransferHeader.serializer(),
                    headerFile.readText(Charsets.UTF_8),
                )
                val audioFile = File(pendingDir, "${header.sessionId}.m4a")
                if (audioFile.exists() && audioFile.length() > 0L) {
                    PendingSession(header = header, audioFile = audioFile, headerFile = headerFile)
                } else {
                    headerFile.delete()
                    null
                }
            }.getOrNull()
        }.sortedBy { it.header.startedAtMs }
    }

    fun getPending(sessionId: String): PendingSession? {
        val headerFile = File(pendingDir, "$sessionId.json")
        val audioFile = File(pendingDir, "$sessionId.m4a")
        if (!headerFile.exists() || !audioFile.exists()) return null
        return runCatching {
            val header = ProtocolJson.decodeFromString(
                AudioTransferHeader.serializer(),
                headerFile.readText(Charsets.UTF_8),
            )
            PendingSession(header = header, audioFile = audioFile, headerFile = headerFile)
        }.getOrNull()
    }

    fun deleteSession(sessionId: String) {
        File(pendingDir, "$sessionId.m4a").delete()
        File(pendingDir, "$sessionId.json").delete()
        refreshPendingCount()
    }

    fun refreshPendingCount() {
        val count = pendingDir.listFiles { file -> file.extension == "json" }?.size ?: 0
        stateManager.updatePendingCount(count)
    }
}
