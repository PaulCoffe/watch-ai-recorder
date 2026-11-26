package dev.watchairecorder.wear.datalayer

import com.google.android.gms.wearable.CapabilityInfo
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import dev.watchairecorder.wear.WatchApp
import dev.watchairecorder.wear.protocol.DataLayerPaths
import dev.watchairecorder.wear.protocol.ProtocolJson
import dev.watchairecorder.wear.protocol.WatchAckPayload

class WearAckListenerService : WearableListenerService() {

    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path != DataLayerPaths.CMD_ACK) return

        val ack = runCatching {
            ProtocolJson.decodeFromString(
                WatchAckPayload.serializer(),
                messageEvent.data.toString(Charsets.UTF_8),
            )
        }.getOrNull() ?: return

        val app = application as WatchApp
        app.stateManager.onAckReceived(ack)

        if (ack.ackFor == "transfer" && ack.status == "ok") {
            app.pendingStore.deleteSession(ack.sessionId)
        }
    }

    override fun onCapabilityChanged(capabilityInfo: CapabilityInfo) {
        if (capabilityInfo.name == DataLayerPaths.CAPABILITY_PHONE && capabilityInfo.nodes.isNotEmpty()) {
            val app = application as WatchApp
            app.transferCoordinator.flushPendingToPhoneAsync()
        }
    }
}
