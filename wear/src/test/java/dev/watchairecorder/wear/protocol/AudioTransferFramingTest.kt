package dev.watchairecorder.wear.protocol

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

class AudioTransferFramingTest {

    @Test
    fun `writeFramedAudio prefixes 4-byte big-endian header length followed by JSON and raw audio`() {
        val audioBytes = byteArrayOf(0x00, 0x01, 0x02, 0x7F, 0x10, 0x20)
        val header = AudioTransferHeader(
            sessionId = "550e8400-e29b-41d4-a716-446655440000",
            startedAtMs = 1764192000000L,
            stoppedAtMs = 1764192095000L,
            source = "watch",
            watchSampleRate = 48000,
            durationMs = 95000L,
            codec = "aac_m4a",
            fileSizeBytes = audioBytes.size.toLong(),
            sha256 = AudioTransferFraming.computeSha256(ByteArrayInputStream(audioBytes)),
        )

        val out = ByteArrayOutputStream()
        AudioTransferFraming.writeFramedAudio(
            output = out,
            header = header,
            audioInput = ByteArrayInputStream(audioBytes),
        )
        val framed = out.toByteArray()

        val encodedLength = ByteBuffer.wrap(framed, 0, 4)
            .order(ByteOrder.BIG_ENDIAN)
            .int
        assertTrue(encodedLength in AudioTransferFraming.MIN_HEADER_BYTES..AudioTransferFraming.MAX_HEADER_BYTES)
        assertEquals(4 + encodedLength + audioBytes.size, framed.size)

        val input = ByteArrayInputStream(framed)
        val decodedHeader = AudioTransferFraming.readHeader(input)
        assertEquals(header, decodedHeader)

        val trailingAudio = input.readBytes()
        assertArrayEquals(audioBytes, trailingAudio)
    }

    @Test(expected = IllegalArgumentException::class)
    fun `encodeHeaderBytes rejects oversized headers above 65536 bytes`() {
        val oversizedHeader = AudioTransferHeader(
            sessionId = "x".repeat(70_000),
            startedAtMs = 1L,
            stoppedAtMs = 2L,
            durationMs = 1L,
            fileSizeBytes = 10L,
            sha256 = "abc",
        )
        AudioTransferFraming.encodeHeaderBytes(oversizedHeader)
    }

    @Test
    fun `computeSha256 matches standard test vector`() {
        val digest = AudioTransferFraming.computeSha256(
            ByteArrayInputStream("abc".toByteArray(Charsets.UTF_8)),
        )
        assertEquals(
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            digest,
        )
    }
}
