package dev.watchairecorder.wear.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProtocolSerializationTest {

    @Test
    fun `start command serializes exact contract keys with explicit null stopped_at_ms`() {
        val payload = WatchCommandPayload(
            sessionId = "550e8400-e29b-41d4-a716-446655440000",
            startedAtMs = 1764192000000L,
            stoppedAtMs = null,
            source = "watch",
            watchSampleRate = 48000,
        )

        val json = ProtocolJson.encodeToString(WatchCommandPayload.serializer(), payload)
        assertTrue(json.contains("\"session_id\":\"550e8400-e29b-41d4-a716-446655440000\""))
        assertTrue(json.contains("\"started_at_ms\":1764192000000"))
        assertTrue(json.contains("\"stopped_at_ms\":null"))
        assertTrue(json.contains("\"source\":\"watch\""))
        assertTrue(json.contains("\"watch_sample_rate\":48000"))

        val decoded = ProtocolJson.decodeFromString(WatchCommandPayload.serializer(), json)
        assertEquals(payload, decoded)
    }

    @Test
    fun `stop command serializes stopped_at_ms timestamp`() {
        val payload = WatchCommandPayload(
            sessionId = "550e8400-e29b-41d4-a716-446655440000",
            startedAtMs = 1764192000000L,
            stoppedAtMs = 1764192095000L,
            source = "watch",
            watchSampleRate = 48000,
        )

        val json = ProtocolJson.encodeToString(WatchCommandPayload.serializer(), payload)
        assertTrue(json.contains("\"stopped_at_ms\":1764192095000"))

        val decoded = ProtocolJson.decodeFromString(WatchCommandPayload.serializer(), json)
        assertEquals(1764192095000L, decoded.stoppedAtMs)
    }

    @Test
    fun `ack payload parses contract statuses and ignores unknown fields`() {
        val raw = """
            {
              "session_id": "550e8400-e29b-41d4-a716-446655440000",
              "ack_for": "start",
              "status": "skipped_in_pocket",
              "phone_recording": false,
              "in_pocket": true,
              "error_message": null,
              "future_field": "ignored"
            }
        """.trimIndent()

        val ack = ProtocolJson.decodeFromString(WatchAckPayload.serializer(), raw)
        assertEquals("550e8400-e29b-41d4-a716-446655440000", ack.sessionId)
        assertEquals("start", ack.ackFor)
        assertEquals("skipped_in_pocket", ack.status)
        assertFalse(ack.phoneRecording)
        assertTrue(ack.inPocket)
        assertNull(ack.errorMessage)
    }

    @Test
    fun `standalone upload metadata uses watch_only source_type`() {
        val metadata = UploadMetadataJson(
            sessionId = "550e8400-e29b-41d4-a716-446655440000",
            startedAtMs = 1764192000000L,
            stoppedAtMs = 1764192095000L,
            sourceType = "watch_only",
            watchSampleRate = 48000,
            deviceInfo = DeviceInfo(watchModel = "Samsung Galaxy Watch"),
        )

        val json = ProtocolJson.encodeToString(UploadMetadataJson.serializer(), metadata)
        assertTrue(json.contains("\"source_type\":\"watch_only\""))
        assertTrue(json.contains("\"watch_model\":\"Samsung Galaxy Watch\""))
    }
}
