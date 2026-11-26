package dev.watchairecorder.wear.sync

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import dev.watchairecorder.wear.WatchApp
import kotlinx.coroutines.delay

class PendingUploadWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val app = applicationContext as WatchApp
        if (app.pendingStore.listPending().isEmpty()) {
            return Result.success()
        }

        val attempted = app.transferCoordinator.syncPendingWithFallback()
        if (attempted) {
            // Allow brief window for DataLayer /watch_ai/cmd/ack cleanup if phone received stream.
            delay(1_500L)
        }

        return if (app.pendingStore.listPending().isEmpty()) {
            Result.success()
        } else {
            Result.retry()
        }
    }
}
