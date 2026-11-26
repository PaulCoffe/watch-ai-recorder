package dev.watchairecorder.wear.sync

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import dev.watchairecorder.wear.data.PendingSessionStore
import dev.watchairecorder.wear.data.WatchSettingsRepository
import dev.watchairecorder.wear.datalayer.DataLayerClient
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.TimeUnit

class TransferCoordinator(
    private val context: Context,
    private val appScope: CoroutineScope,
    private val pendingStore: PendingSessionStore,
    private val dataLayerClient: DataLayerClient,
    private val settingsRepository: WatchSettingsRepository,
    private val standaloneUploader: StandaloneUploader = StandaloneUploader(),
) {
    private val transferMutex = Mutex()

    fun onRecordingStoppedAsync(
        sessionId: String,
        startedAtMs: Long,
        stoppedAtMs: Long,
        sampleRateHz: Int,
    ) {
        appScope.launch(Dispatchers.IO) {
            dataLayerClient.sendStopCommand(
                sessionId = sessionId,
                startedAtMs = startedAtMs,
                stoppedAtMs = stoppedAtMs,
                sampleRateHz = sampleRateHz,
            )
            val phoneSent = flushPendingToPhone()
            if (!phoneSent) {
                enqueuePendingWork()
            }
        }
    }

    fun flushPendingToPhoneAsync() {
        appScope.launch(Dispatchers.IO) {
            flushPendingToPhone()
        }
    }

    suspend fun flushPendingToPhone(): Boolean = transferMutex.withLock {
        val pendingList = pendingStore.listPending()
        if (pendingList.isEmpty()) return true
        dataLayerClient.findPhoneNodeId() ?: return false

        var allStreamed = true
        for (item in pendingList) {
            val streamed = dataLayerClient.transferPendingSession(item)
            if (!streamed) {
                allStreamed = false
            }
        }
        return allStreamed
    }

    suspend fun syncPendingWithFallback(): Boolean {
        if (flushPendingToPhone()) {
            return true
        }

        val settings = settingsRepository.getSettings()
        if (!settings.standaloneFallbackEnabled || settings.serverUrl.isBlank()) {
            return false
        }
        if (!isWifiOrUnmeteredConnected()) {
            return false
        }

        return transferMutex.withLock {
            val pendingList = pendingStore.listPending()
            if (pendingList.isEmpty()) return true

            var allUploaded = true
            for (item in pendingList) {
                val uploaded = standaloneUploader.upload(item, settings)
                if (uploaded) {
                    pendingStore.deleteSession(item.header.sessionId)
                } else {
                    allUploaded = false
                }
            }
            allUploaded
        }
    }

    fun enqueuePendingWork() {
        val request = OneTimeWorkRequestBuilder<PendingUploadWorker>()
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(NetworkType.NOT_REQUIRED)
                    .build(),
            )
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .build()

        WorkManager.getInstance(context).enqueueUniqueWork(
            WORK_NAME,
            ExistingWorkPolicy.REPLACE,
            request,
        )
    }

    private fun isWifiOrUnmeteredConnected(): Boolean {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return false
        val network = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(network) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED))
    }

    companion object {
        private const val WORK_NAME = "watch_pending_audio_sync"
    }
}
