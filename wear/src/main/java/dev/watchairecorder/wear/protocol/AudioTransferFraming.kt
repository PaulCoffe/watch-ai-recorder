package dev.watchairecorder.wear.protocol

import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest

object AudioTransferFraming {
    const val MIN_HEADER_BYTES = 2
    const val MAX_HEADER_BYTES = 65_536
    private const val BUFFER_SIZE = 8 * 1024

    fun encodeHeaderBytes(header: AudioTransferHeader): ByteArray {
        val jsonText = ProtocolJson.encodeToString(AudioTransferHeader.serializer(), header)
        val bytes = jsonText.toByteArray(Charsets.UTF_8)
        require(bytes.size in MIN_HEADER_BYTES..MAX_HEADER_BYTES) {
            "AudioTransferHeader length ${bytes.size} out of bounds ($MIN_HEADER_BYTES..$MAX_HEADER_BYTES)"
        }
        return bytes
    }

    fun writeFramedAudio(
        output: OutputStream,
        header: AudioTransferHeader,
        audioInput: InputStream,
    ) {
        val headerBytes = encodeHeaderBytes(header)
        val dataOut = DataOutputStream(output)
        dataOut.writeInt(headerBytes.size)
        dataOut.write(headerBytes)
        audioInput.copyTo(dataOut, BUFFER_SIZE)
        dataOut.flush()
    }

    fun readHeader(input: InputStream): AudioTransferHeader {
        val dataIn = DataInputStream(input)
        val length = dataIn.readInt()
        require(length in MIN_HEADER_BYTES..MAX_HEADER_BYTES) {
            "Invalid AudioTransferHeader length: $length"
        }
        val headerBytes = ByteArray(length)
        dataIn.readFully(headerBytes)
        return ProtocolJson.decodeFromString(
            AudioTransferHeader.serializer(),
            headerBytes.toString(Charsets.UTF_8),
        )
    }

    fun computeSha256(file: File): String =
        file.inputStream().buffered().use { computeSha256(it) }

    fun computeSha256(input: InputStream): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(BUFFER_SIZE)
        var read = input.read(buffer)
        while (read != -1) {
            if (read > 0) {
                digest.update(buffer, 0, read)
            }
            read = input.read(buffer)
        }
        return digest.digest().joinToString(separator = "") { byte ->
            "%02x".format(byte)
        }
    }
}
