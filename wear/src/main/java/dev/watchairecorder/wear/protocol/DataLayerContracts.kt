package dev.watchairecorder.wear.protocol

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

object DataLayerPaths {
    const val CAPABILITY_PHONE = "watch_ai_recorder_phone"
    const val CAPABILITY_WATCH = "watch_ai_recorder_watch"

    const val CMD_START = "/watch_ai/cmd/start"
    const val CMD_STOP = "/watch_ai/cmd/stop"
    const val CMD_ACK = "/watch_ai/cmd/ack"
    const val AUDIO_TRANSFER = "/watch_ai/audio/transfer"
}

object AudioFormatSpec {
    const val SAMPLE_RATE_HZ = 48_000
    const val BITRATE_BPS = 64_000
    const val CHANNELS = 1
    const val CODEC_TAG = "aac_m4a"
}

@OptIn(ExperimentalSerializationApi::class)
val ProtocolJson: Json = Json {
    ignoreUnknownKeys = true
    encodeDefaults = true
    explicitNulls = true
}

@Serializable
data class WatchCommandPayload(
    @SerialName("session_id") val sessionId: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("source") val source: String = "watch",
    @SerialName("watch_sample_rate") val watchSampleRate: Int = AudioFormatSpec.SAMPLE_RATE_HZ,
)

@Serializable
data class WatchAckPayload(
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
    @SerialName("stopped_at_ms") val stoppedAtMs: Long,
    @SerialName("source") val source: String = "watch",
    @SerialName("watch_sample_rate") val watchSampleRate: Int = AudioFormatSpec.SAMPLE_RATE_HZ,
    @SerialName("duration_ms") val durationMs: Long,
    @SerialName("codec") val codec: String = AudioFormatSpec.CODEC_TAG,
    @SerialName("file_size_bytes") val fileSizeBytes: Long,
    @SerialName("sha256") val sha256: String,
)

@Serializable
data class DeviceInfo(
    @SerialName("watch_model") val watchModel: String,
    @SerialName("phone_model") val phoneModel: String? = null,
)

@Serializable
data class UploadMetadataJson(
    @SerialName("session_id") val sessionId: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("source_type") val sourceType: String = "watch_only",
    @SerialName("watch_sample_rate") val watchSampleRate: Int = AudioFormatSpec.SAMPLE_RATE_HZ,
    @SerialName("phone_sample_rate") val phoneSampleRate: Int? = null,
    @SerialName("in_pocket") val inPocket: Boolean = false,
    @SerialName("is_flat_face_down") val isFlatFaceDown: Boolean = false,
    @SerialName("lux") val lux: Float? = null,
    @SerialName("proximity_cm") val proximityCm: Float? = null,
    @SerialName("accel_z") val accelZ: Float? = null,
    @SerialName("recording_mode") val recordingMode: String = "watch_only",
    @SerialName("custom_prompt") val customPrompt: String? = null,
    @SerialName("device_info") val deviceInfo: DeviceInfo? = null,
)
