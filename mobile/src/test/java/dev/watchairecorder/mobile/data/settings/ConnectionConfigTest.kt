package dev.watchairecorder.mobile.data.settings

import dev.watchairecorder.mobile.network.ApiJson
import dev.watchairecorder.mobile.network.RemoteSessionDetail
import dev.watchairecorder.mobile.network.UploadMetadataJson
import kotlinx.serialization.encodeToString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ConnectionConfigTest {

    @Test
    fun `self hosted mode requires valid http or https server url`() {
        val blank = ConnectionSettings(connectionMode = ConnectionMode.SELF_HOSTED, serverUrl = "")
        assertFalse(blank.isConfigured())

        val invalidScheme = ConnectionSettings(
            connectionMode = ConnectionMode.SELF_HOSTED,
            serverUrl = "ftp://recorder.example.com",
        )
        assertFalse(invalidScheme.isConfigured())

        val valid = ConnectionSettings(
            connectionMode = ConnectionMode.SELF_HOSTED,
            serverUrl = "https://recorder.example.com/",
            bearerToken = "example-token",
        )
        assertTrue(valid.isConfigured())
        assertEquals("https://recorder.example.com", valid.normalizedServerUrl())
    }

    @Test
    fun `byok mode requires non-blank api key and valid base url`() {
        val missingKey = ConnectionSettings(
            connectionMode = ConnectionMode.BYOK_OPENAI,
            byokProvider = ByokProvider.GROQ,
            byokApiKey = "   ",
            byokBaseUrl = ByokProvider.GROQ.defaultBaseUrl,
        )
        assertFalse(missingKey.isConfigured())

        val configured = missingKey.copy(byokApiKey = "sk-test-placeholder")
        assertTrue(configured.isConfigured())
        assertEquals("https://api.groq.com/openai/v1", configured.normalizedByokBaseUrl())
    }

    @Test
    fun `webhook mode validates webhook url`() {
        val unconfigured = ConnectionSettings(
            connectionMode = ConnectionMode.WEBHOOK,
            webhookUrl = "not-a-url",
        )
        assertFalse(unconfigured.isConfigured())

        val configured = unconfigured.copy(webhookUrl = "https://hooks.example.com/ingest")
        assertTrue(configured.isConfigured())
    }

    @Test
    fun `recording mode maps to contract wire values`() {
        assertEquals("auto", RecordingMode.AUTO.wireValue)
        assertEquals("watch_only", RecordingMode.WATCH_ONLY.wireValue)
        assertEquals("always_duet", RecordingMode.ALWAYS_DUET.wireValue)
        assertEquals(RecordingMode.WATCH_ONLY, RecordingMode.fromWireValue("watch_only"))
        assertEquals(RecordingMode.AUTO, RecordingMode.fromWireValue("unknown"))
    }

    @Test
    fun `upload metadata serializes snake_case fields per contracts`() {
        val metadata = UploadMetadataJson(
            sessionId = "550e8400-e29b-41d4-a716-446655440000",
            startedAtMs = 1764192000000L,
            stoppedAtMs = 1764192095000L,
            sourceType = "duet",
            phoneSampleRate = 48000,
            inPocket = false,
            isFlatFaceDown = true,
            lux = 0.0f,
            proximityCm = 0.0f,
            accelZ = -9.78f,
            recordingMode = "auto",
        )

        val json = ApiJson.encodeToString(metadata)
        assertTrue(json.contains("\"session_id\":\"550e8400-e29b-41d4-a716-446655440000\""))
        assertTrue(json.contains("\"source_type\":\"duet\""))
        assertTrue(json.contains("\"is_flat_face_down\":true"))
        assertTrue(json.contains("\"in_pocket\":false"))
        assertTrue(json.contains("\"recording_mode\":\"auto\""))
    }

    @Test
    fun `api json coerces nullable backend fields for queued sessions`() {
        val queuedDetailJson = """
            {
              "session_id": "550e8400-e29b-41d4-a716-446655440000",
              "status": "queued",
              "source_type": "duet",
              "started_at_ms": 1764192000000,
              "duration_sec": null,
              "audio": {
                "selected_track": null
              }
            }
        """.trimIndent()

        val decoded = ApiJson.decodeFromString(RemoteSessionDetail.serializer(), queuedDetailJson)
        assertEquals("queued", decoded.status)
        assertEquals(0.0, decoded.durationSec, 0.001)
        assertEquals("watch", decoded.audio?.selectedTrack)
    }
}
