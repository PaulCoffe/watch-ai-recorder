package dev.watchairecorder.mobile.wear

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

object WatchPaths {
    const val CAPABILITY_WATCH = "watch_ai_recorder_watch"
    const val CAPABILITY_PHONE = "watch_ai_recorder_phone"
    const val CMD_START = "/watch_ai/cmd/start"
    const val CMD_STOP = "/watch_ai/cmd/stop"
    const val CMD_ACK = "/watch_ai/cmd/ack"
    const val AUDIO_TRANSFER = "/watch_ai/audio/transfer"
}

val WatchJson: Json = Json {
    ignoreUnknownKeys = true
    encodeDefaults = true
}

@Serializable
data class WatchCommandPayload(
    @SerialName("session_id") val sessionId: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("source") val source: String = "watch",
    @SerialName("watch_sample_rate") val watchSampleRate: Int = 16000,
)

@Serializable
data class AckPayload(
    @SerialName("session_id") val sessionId: String,
    @SerialName("ack_for") val ackFor: String,
    @SerialName("status") val status: String,
    @SerialName("phone_recording") val phoneRecording: Boolean = false,
    @SerialName("in_pocket") val inPocket: Boolean = false,
    @SerialName("error_message") val errorMessage: String? = null,
)

@Serializable
data class AudioTransferHeader(
    @SerialName("session_id") val sessionId: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("source") val source: String = "watch",
    @SerialName("watch_sample_rate") val watchSampleRate: Int = 16000,
    @SerialName("duration_ms") val durationMs: Long = 0L,
    @SerialName("codec") val codec: String = "aac_m4a",
    @SerialName("file_size_bytes") val fileSizeBytes: Long = 0L,
    @SerialName("sha256") val sha256: String = "",
)
