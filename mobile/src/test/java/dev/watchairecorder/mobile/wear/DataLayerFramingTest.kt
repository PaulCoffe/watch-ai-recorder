package dev.watchairecorder.mobile.wear

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.io.IOException

class DataLayerFramingTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun `round trip framed stream parses header and verifies sha256`() {
        val fakeAudio = ByteArray(4096) { idx -> (idx % 251).toByte() }
        val sha256 = DataLayerFraming.sha256Hex(fakeAudio)
        val header = AudioTransferHeader(
            sessionId = "550e8400-e29b-41d4-a716-446655440000",
            startedAtMs = 1764192000000L,
            stoppedAtMs = 1764192095000L,
            source = "watch",
            watchSampleRate = 16000,
            durationMs = 95000L,
            codec = "aac_m4a",
            fileSizeBytes = fakeAudio.size.toLong(),
            sha256 = sha256,
        )

        val wireOut = ByteArrayOutputStream()
        DataLayerFraming.writeFramedStream(header, ByteArrayInputStream(fakeAudio), wireOut)

        val destFile = File(tempFolder.root, "received_watch.m4a")
        val result = DataLayerFraming.readFramedStream(
            ByteArrayInputStream(wireOut.toByteArray()),
            destFile,
        )

        assertEquals(header.sessionId, result.header.sessionId)
        assertEquals(95000L, result.header.durationMs)
        assertEquals(fakeAudio.size.toLong(), result.bytesWritten)
        assertEquals(sha256, result.sha256Hex)
        assertArrayEquals(fakeAudio, destFile.readBytes())
    }

    @Test(expected = IllegalArgumentException::class)
    fun `rejects invalid header length`() {
        val badOut = ByteArrayOutputStream()
        DataOutputStream(badOut).apply {
            writeInt(DataLayerFraming.MAX_HEADER_BYTES + 1)
            flush()
        }

        val destFile = File(tempFolder.root, "bad_len.m4a")
        DataLayerFraming.readFramedStream(ByteArrayInputStream(badOut.toByteArray()), destFile)
    }

    @Test
    fun `rejects truncated audio payload and deletes partial file`() {
        val fullAudio = ByteArray(1024) { 0x42 }
        val header = AudioTransferHeader(
            sessionId = "session-truncated",
            startedAtMs = 1000L,
            fileSizeBytes = 1024L,
            sha256 = DataLayerFraming.sha256Hex(fullAudio),
        )
        val headerBytes = WatchJson.encodeToString(AudioTransferHeader.serializer(), header).encodeToByteArray()

        val truncatedOut = ByteArrayOutputStream()
        DataOutputStream(truncatedOut).apply {
            writeInt(headerBytes.size)
            write(headerBytes)
            write(fullAudio, 0, 512)
            flush()
        }

        val destFile = File(tempFolder.root, "truncated.m4a")
        var threw = false
        try {
            DataLayerFraming.readFramedStream(ByteArrayInputStream(truncatedOut.toByteArray()), destFile)
        } catch (_: IOException) {
            threw = true
        }

        assertTrue(threw)
        assertFalse(destFile.exists())
    }

    @Test
    fun `decodes start stop and ack command payloads matching contracts`() {
        val startJson = """
            {
              "session_id": "550e8400-e29b-41d4-a716-446655440000",
              "started_at_ms": 1764192000000,
              "stopped_at_ms": null,
              "source": "watch",
              "watch_sample_rate": 16000
            }
        """.trimIndent()
        val parsedStart = WatchJson.decodeFromString(WatchCommandPayload.serializer(), startJson)
        assertEquals("550e8400-e29b-41d4-a716-446655440000", parsedStart.sessionId)
        assertEquals(16000, parsedStart.watchSampleRate)

        val ack = AckPayload(
            sessionId = parsedStart.sessionId,
            ackFor = "start",
            status = "ok",
            phoneRecording = true,
            inPocket = false,
        )
        val encodedAck = WatchJson.encodeToString(AckPayload.serializer(), ack)
        assertTrue(encodedAck.contains("\"ack_for\":\"start\""))
        assertTrue(encodedAck.contains("\"phone_recording\":true"))
    }
}
