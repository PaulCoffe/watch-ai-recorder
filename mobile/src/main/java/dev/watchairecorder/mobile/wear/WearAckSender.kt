package dev.watchairecorder.mobile.wear

import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.tasks.await

object WearAckSender {
    private const val TAG = "WearAckSender"

    suspend fun sendAck(
        context: Context,
        nodeId: String?,
        ack: AckPayload,
    ) {
        val bytes = WatchJson.encodeToString(AckPayload.serializer(), ack).encodeToByteArray()
        val messageClient = Wearable.getMessageClient(context)
        try {
            val targetNodes = if (!nodeId.isNullOrBlank()) {
                listOf(nodeId)
            } else {
                Wearable.getNodeClient(context).connectedNodes.await().map { it.id }
            }
            for (target in targetNodes) {
                messageClient.sendMessage(target, WatchPaths.CMD_ACK, bytes).await()
            }
        } catch (e: Exception) {
            Log.w(TAG, "Failed to send ACK ${ack.ackFor} for ${ack.sessionId}: ${e.message}")
        }
    }
}
