package dev.watchairecorder.mobile.wear

import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest

data class FramedTransferResult(
    val header: AudioTransferHeader,
    val bytesWritten: Long,
    val sha256Hex: String,
)

object DataLayerFraming {
    const val MIN_HEADER_BYTES = 2
    const val MAX_HEADER_BYTES = 65536
    private const val BUFFER_SIZE = 16 * 1024

    fun readFramedStream(
        input: InputStream,
        destinationFile: File,
    ): FramedTransferResult {
        val dataIn = DataInputStream(input)
        val headerLength = dataIn.readInt()
        if (headerLength !in MIN_HEADER_BYTES..MAX_HEADER_BYTES) {
            throw IllegalArgumentException(
                "Invalid DataLayer header length: $headerLength (expected $MIN_HEADER_BYTES..$MAX_HEADER_BYTES)"
            )
        }

        val headerBytes = ByteArray(headerLength)
        dataIn.readFully(headerBytes)
        val header = WatchJson.decodeFromString(
            AudioTransferHeader.serializer(),
            headerBytes.decodeToString(),
        )

        destinationFile.parentFile?.mkdirs()
        val digest = MessageDigest.getInstance("SHA-256")
        var totalBytes = 0L
        val buffer = ByteArray(BUFFER_SIZE)

        try {
            FileOutputStream(destinationFile).use { fos ->
                while (true) {
                    val read = input.read(buffer)
                    if (read <= 0) break
                    fos.write(buffer, 0, read)
                    digest.update(buffer, 0, read)
                    totalBytes += read
                }
                fos.flush()
            }

            if (totalBytes <= 0L) {
                throw IOException("Empty audio payload received for session ${header.sessionId}")
            }
            if (header.fileSizeBytes > 0L && totalBytes != header.fileSizeBytes) {
                throw IOException(
                    "Audio byte count mismatch for ${header.sessionId}: expected ${header.fileSizeBytes}, got $totalBytes"
                )
            }
            val actualSha256 = digest.digest().toHexString()
            if (header.sha256.isNotBlank() && !actualSha256.equals(header.sha256, ignoreCase = true)) {
                throw IOException(
                    "Audio SHA-256 mismatch for ${header.sessionId}: expected ${header.sha256}, got $actualSha256"
                )
            }

            return FramedTransferResult(
                header = header,
                bytesWritten = totalBytes,
                sha256Hex = actualSha256,
            )
        } catch (t: Throwable) {
            destinationFile.delete()
            throw t
        }
    }

    fun writeFramedStream(
        header: AudioTransferHeader,
        audioInput: InputStream,
        output: OutputStream,
    ) {
        val headerBytes = WatchJson.encodeToString(AudioTransferHeader.serializer(), header)
            .encodeToByteArray()
        require(headerBytes.size in MIN_HEADER_BYTES..MAX_HEADER_BYTES) {
            "Header size ${headerBytes.size} exceeds bounds"
        }
        val dataOut = DataOutputStream(output)
        dataOut.writeInt(headerBytes.size)
        dataOut.write(headerBytes)
        audioInput.copyTo(dataOut, BUFFER_SIZE)
        dataOut.flush()
    }

    fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).toHexString()

    private fun ByteArray.toHexString(): String =
        joinToString(separator = "") { "%02x".format(it) }
}
