package dev.watchairecorder.wear

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import dev.watchairecorder.wear.data.PendingSessionStore
import dev.watchairecorder.wear.data.WatchSettingsRepository
import dev.watchairecorder.wear.datalayer.DataLayerClient
import dev.watchairecorder.wear.state.RecordingStateManager
import dev.watchairecorder.wear.sync.TransferCoordinator
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

class WatchApp : Application() {

    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    val stateManager by lazy { RecordingStateManager() }
    val pendingStore by lazy { PendingSessionStore(this, stateManager) }
    val settingsRepository by lazy { WatchSettingsRepository(this) }
    val dataLayerClient by lazy { DataLayerClient(this) }
    val transferCoordinator by lazy {
        TransferCoordinator(
            context = this,
            appScope = appScope,
            pendingStore = pendingStore,
            dataLayerClient = dataLayerClient,
            settingsRepository = settingsRepository,
        )
    }

    override fun onCreate() {
        super.onCreate()
        ensureNotificationChannel()
        pendingStore.refreshPendingCount()
        if (pendingStore.listPending().isNotEmpty()) {
            transferCoordinator.enqueuePendingWork()
        }
    }

    fun ensureNotificationChannel() {
        val manager = getSystemService(NotificationManager::class.java) ?: return
        val existing = manager.getNotificationChannel(CHANNEL_ID)
        if (existing == null) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                getString(R.string.notification_channel_name),
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = getString(R.string.notification_channel_desc)
                setShowBadge(false)
            }
            manager.createNotificationChannel(channel)
        }
    }

    companion object {
        const val CHANNEL_ID = "watch_recorder_channel"
    }
}
