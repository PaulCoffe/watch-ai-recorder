package dev.watchairecorder.wear.datalayer

import android.content.Context
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.Node
import com.google.android.gms.wearable.Wearable
import dev.watchairecorder.wear.data.PendingSession
import dev.watchairecorder.wear.protocol.AudioFormatSpec
import dev.watchairecorder.wear.protocol.AudioTransferFraming
import dev.watchairecorder.wear.protocol.DataLayerPaths
import dev.watchairecorder.wear.protocol.ProtocolJson
import dev.watchairecorder.wear.protocol.WatchCommandPayload
import kotlinx.coroutines.tasks.await

class DataLayerClient(private val context: Context) {

    private val capabilityClient by lazy { Wearable.getCapabilityClient(context) }
    private val nodeClient by lazy { Wearable.getNodeClient(context) }
    private val messageClient by lazy { Wearable.getMessageClient(context) }
    private val channelClient by lazy { Wearable.getChannelClient(context) }

    suspend fun findPhoneNodeId(): String? {
        val capableNodes = runCatching {
            capabilityClient
                .getCapability(DataLayerPaths.CAPABILITY_PHONE, CapabilityClient.FILTER_REACHABLE)
                .await()
                .nodes
        }.getOrDefault(emptySet())

        pickBestNode(capableNodes)?.let { return it.id }

        val connectedNodes = runCatching {
            nodeClient.connectedNodes.await()
        }.getOrDefault(emptyList())

        return pickBestNode(connectedNodes)?.id
    }

    suspend fun sendStartCommand(
        sessionId: String,
        startedAtMs: Long,
        sampleRateHz: Int = AudioFormatSpec.SAMPLE_RATE_HZ,
    ): Boolean {
        val payload = WatchCommandPayload(
            sessionId = sessionId,
            startedAtMs = startedAtMs,
            stoppedAtMs = null,
            source = "watch",
            watchSampleRate = sampleRateHz,
        )
        return sendCommand(DataLayerPaths.CMD_START, payload)
    }

    suspend fun sendStopCommand(
        sessionId: String,
        startedAtMs: Long,
        stoppedAtMs: Long,
        sampleRateHz: Int = AudioFormatSpec.SAMPLE_RATE_HZ,
    ): Boolean {
        val payload = WatchCommandPayload(
            sessionId = sessionId,
            startedAtMs = startedAtMs,
            stoppedAtMs = stoppedAtMs,
            source = "watch",
            watchSampleRate = sampleRateHz,
        )
        return sendCommand(DataLayerPaths.CMD_STOP, payload)
    }

    private suspend fun sendCommand(path: String, payload: WatchCommandPayload): Boolean {
        val nodeId = findPhoneNodeId() ?: return false
        val bytes = ProtocolJson.encodeToString(WatchCommandPayload.serializer(), payload)
            .toByteArray(Charsets.UTF_8)
        return runCatching {
            messageClient.sendMessage(nodeId, path, bytes).await()
            true
        }.getOrDefault(false)
    }

    suspend fun transferPendingSession(pending: PendingSession): Boolean {
        val nodeId = findPhoneNodeId() ?: return false
        if (!pending.audioFile.exists() || pending.audioFile.length() <= 0L) {
            return false
        }

        val channel = runCatching {
            channelClient.openChannel(nodeId, DataLayerPaths.AUDIO_TRANSFER).await()
        }.getOrNull() ?: return false

        return try {
            val outputStream = channelClient.getOutputStream(channel).await()
            outputStream.use { out ->
                pending.audioFile.inputStream().buffered().use { input ->
                    AudioTransferFraming.writeFramedAudio(
                        output = out,
                        header = pending.header,
                        audioInput = input,
                    )
                }
            }
            true
        } catch (_: Exception) {
            false
        } finally {
            runCatching { channelClient.close(channel).await() }
        }
    }

    private fun pickBestNode(nodes: Collection<Node>): Node? =
        nodes.firstOrNull { it.isNearby } ?: nodes.firstOrNull()
}
