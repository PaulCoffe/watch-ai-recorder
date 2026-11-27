package dev.watchairecorder.mobile.network

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

val ApiJson: Json = Json {
    ignoreUnknownKeys = true
    encodeDefaults = true
    coerceInputValues = true
}

@Serializable
data class DeviceInfoJson(
    @SerialName("watch_model") val watchModel: String = "WearOS",
    @SerialName("phone_model") val phoneModel: String = "Android",
)

@Serializable
data class UploadMetadataJson(
    @SerialName("session_id") val sessionId: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("source_type") val sourceType: String,
    @SerialName("watch_sample_rate") val watchSampleRate: Int = 16000,
    @SerialName("phone_sample_rate") val phoneSampleRate: Int? = null,
    @SerialName("in_pocket") val inPocket: Boolean = false,
    @SerialName("is_flat_face_down") val isFlatFaceDown: Boolean = false,
    @SerialName("lux") val lux: Float? = null,
    @SerialName("proximity_cm") val proximityCm: Float? = null,
    @SerialName("accel_z") val accelZ: Float? = null,
    @SerialName("recording_mode") val recordingMode: String = "auto",
    @SerialName("custom_prompt") val customPrompt: String? = null,
    @SerialName("device_info") val deviceInfo: DeviceInfoJson = DeviceInfoJson(),
)

@Serializable
data class HealthResponse(
    @SerialName("status") val status: String,
    @SerialName("version") val version: String = "",
    @SerialName("whisper_backend") val whisperBackend: String = "",
    @SerialName("diarization_backend") val diarizationBackend: String = "",
    @SerialName("llm_backend") val llmBackend: String = "",
    @SerialName("obsidian_enabled") val obsidianEnabled: Boolean = false,
    @SerialName("auth_required") val authRequired: Boolean = false,
)

@Serializable
data class UploadResponse(
    @SerialName("session_id") val sessionId: String,
    @SerialName("status") val status: String,
    @SerialName("duplicate") val duplicate: Boolean = false,
    @SerialName("created_at") val createdAt: String? = null,
)

@Serializable
data class RemoteActionItem(
    @SerialName("text") val text: String,
    @SerialName("done") val done: Boolean = false,
)

@Serializable
data class RemoteTelemetry(
    @SerialName("in_pocket") val inPocket: Boolean = false,
    @SerialName("is_flat_face_down") val isFlatFaceDown: Boolean = false,
    @SerialName("lux") val lux: Float? = null,
    @SerialName("proximity_cm") val proximityCm: Float? = null,
    @SerialName("accel_z") val accelZ: Float? = null,
)

@Serializable
data class RemoteAudioInfo(
    @SerialName("selected_track") val selectedTrack: String = "watch",
    @SerialName("sync_offset_ms") val syncOffsetMs: Double? = null,
    @SerialName("watch_snr_db") val watchSnrDb: Double? = null,
    @SerialName("phone_snr_db") val phoneSnrDb: Double? = null,
    @SerialName("phone_discarded_reason") val phoneDiscardedReason: String? = null,
    @SerialName("mix_url") val mixUrl: String? = null,
    @SerialName("watch_url") val watchUrl: String? = null,
    @SerialName("phone_url") val phoneUrl: String? = null,
)

@Serializable
data class TranscriptUtteranceDto(
    @SerialName("speaker_id") val speakerId: String,
    @SerialName("speaker_name") val speakerName: String? = null,
    @SerialName("start_sec") val startSec: Double = 0.0,
    @SerialName("end_sec") val endSec: Double = 0.0,
    @SerialName("text") val text: String,
    @SerialName("is_overlap") val isOverlap: Boolean = false,
)

@Serializable
data class SpeakerInfoDto(
    @SerialName("speaker_id") val speakerId: String,
    @SerialName("display_name") val displayName: String,
    @SerialName("talk_time_sec") val talkTimeSec: Double = 0.0,
)

@Serializable
data class SpeakerRenameRequest(
    @SerialName("speaker_id") val speakerId: String,
    @SerialName("display_name") val displayName: String,
)

@Serializable
data class RemoteSessionSummary(
    @SerialName("session_id") val sessionId: String,
    @SerialName("status") val status: String,
    @SerialName("source_type") val sourceType: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("duration_sec") val durationSec: Double = 0.0,
    @SerialName("title") val title: String? = null,
    @SerialName("category") val category: String? = null,
    @SerialName("summary") val summary: String? = null,
    @SerialName("tags") val tags: List<String> = emptyList(),
    @SerialName("selected_track") val selectedTrack: String = "watch",
    @SerialName("speakers_count") val speakersCount: Int = 0,
    @SerialName("action_items_count") val actionItemsCount: Int = 0,
    @SerialName("obsidian_exported") val obsidianExported: Boolean = false,
    @SerialName("keep_audio") val keepAudio: Boolean = false,
)

@Serializable
data class RemoteSessionsPage(
    @SerialName("items") val items: List<RemoteSessionSummary> = emptyList(),
    @SerialName("total") val total: Int = 0,
    @SerialName("limit") val limit: Int = 50,
    @SerialName("offset") val offset: Int = 0,
)

@Serializable
data class RemoteSessionDetail(
    @SerialName("session_id") val sessionId: String,
    @SerialName("status") val status: String,
    @SerialName("source_type") val sourceType: String,
    @SerialName("started_at_ms") val startedAtMs: Long,
    @SerialName("stopped_at_ms") val stoppedAtMs: Long? = null,
    @SerialName("duration_sec") val durationSec: Double = 0.0,
    @SerialName("title") val title: String? = null,
    @SerialName("category") val category: String? = null,
    @SerialName("summary") val summary: String? = null,
    @SerialName("key_decisions") val keyDecisions: List<String> = emptyList(),
    @SerialName("action_items") val actionItems: List<RemoteActionItem> = emptyList(),
    @SerialName("tags") val tags: List<String> = emptyList(),
    @SerialName("transcript") val transcript: String? = null,
    @SerialName("utterances") val utterances: List<TranscriptUtteranceDto> = emptyList(),
    @SerialName("speakers") val speakers: List<SpeakerInfoDto> = emptyList(),
    @SerialName("language") val language: String? = null,
    @SerialName("telemetry") val telemetry: RemoteTelemetry? = null,
    @SerialName("audio") val audio: RemoteAudioInfo? = null,
    @SerialName("obsidian_exported") val obsidianExported: Boolean = false,
    @SerialName("keep_audio") val keepAudio: Boolean = false,
    @SerialName("error_message") val errorMessage: String? = null,
)

@Serializable
data class KeepAudioPatchRequest(
    @SerialName("keep_audio") val keepAudio: Boolean,
)

@Serializable
data class ReprocessRequest(
    @SerialName("custom_prompt") val customPrompt: String? = null,
)

@Serializable
data class PatchTaskRequest(
    @SerialName("done") val done: Boolean,
)

@Serializable
data class ByokSummaryJson(
    @SerialName("title") val title: String? = null,
    @SerialName("category") val category: String? = null,
    @SerialName("summary") val summary: String? = null,
    @SerialName("key_decisions") val keyDecisions: List<String> = emptyList(),
    @SerialName("action_items") val actionItems: List<RemoteActionItem> = emptyList(),
    @SerialName("tags") val tags: List<String> = emptyList(),
    @SerialName("transcript") val transcript: String? = null,
    @SerialName("utterances") val utterances: List<TranscriptUtteranceDto> = emptyList(),
    @SerialName("speakers") val speakers: List<SpeakerInfoDto> = emptyList(),
)

class HttpStatusException(
    val code: Int,
    override val message: String,
) : Exception("HTTP $code: $message") {
    val isRetryable: Boolean
        get() = code == 408 || code == 429 || code >= 500
}
