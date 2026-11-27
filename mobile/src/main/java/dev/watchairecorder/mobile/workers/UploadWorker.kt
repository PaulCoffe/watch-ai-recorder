package dev.watchairecorder.mobile.workers

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import dev.watchairecorder.mobile.WatchAiApp
import dev.watchairecorder.mobile.data.settings.ConnectionMode
import dev.watchairecorder.mobile.network.HttpStatusException
import kotlinx.coroutines.flow.first
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

class UploadWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val sessionId = inputData.getString(KEY_SESSION_ID) ?: return Result.failure()
        val app = applicationContext as WatchAiApp
        val dao = app.database.recordingDao()
        val session = dao.getSession(sessionId) ?: return Result.failure()
        val settings = app.settingsRepository.settings.first()

        if (!settings.isConfigured()) {
            dao.upsertSession(
                session.copy(
                    syncStatus = "failed",
                    errorMessage = "Сначала настройте режим «${settings.connectionMode.label}»",
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
            return Result.failure()
        }

        val watchFile = session.watchAudioPath?.let(::File)?.takeIf { it.exists() && it.length() > 0L }
        val phoneFile = session.phoneAudioPath?.let(::File)?.takeIf { it.exists() && it.length() > 0L }

        if (watchFile == null && phoneFile == null) {
            dao.upsertSession(
                session.copy(
                    syncStatus = "failed",
                    errorMessage = "Локальные аудиофайлы для отправки не найдены",
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
            return Result.failure()
        }

        dao.upsertSession(
            session.copy(
                syncStatus = "uploading",
                errorMessage = null,
                updatedAtMs = System.currentTimeMillis(),
            ),
        )

        return try {
            when (settings.connectionMode) {
                ConnectionMode.SELF_HOSTED -> {
                    val serverUrl = settings.normalizedServerUrl()
                    val uploadResp = app.selfHostedClient.uploadRecording(
                        serverUrl = serverUrl,
                        bearerToken = settings.bearerToken,
                        session = session,
                        customPrompt = settings.customSummaryPrompt,
                        watchFile = watchFile,
                        phoneFile = phoneFile,
                    )

                    // Server confirmed receipt: clean up local audio cache and store remote endpoints.
                    watchFile?.delete()
                    phoneFile?.delete()

                    val refreshed = dao.getSession(sessionId) ?: session
                    dao.upsertSession(
                        refreshed.copy(
                            status = uploadResp.status,
                            syncStatus = "synced",
                            watchAudioPath = null,
                            phoneAudioPath = null,
                            mixAudioPath = null,
                            remoteAudioWatchUrl = if (watchFile != null) "/api/v1/sessions/$sessionId/audio/watch" else null,
                            remoteAudioPhoneUrl = if (phoneFile != null) "/api/v1/sessions/$sessionId/audio/phone" else null,
                            remoteAudioMixUrl = "/api/v1/sessions/$sessionId/audio/mix",
                            errorMessage = null,
                            updatedAtMs = System.currentTimeMillis(),
                        ),
                    )

                    runCatching {
                        app.selfHostedClient.syncSessionDetailToRoom(
                            serverUrl = serverUrl,
                            bearerToken = settings.bearerToken,
                            sessionId = sessionId,
                            dao = dao,
                        )
                    }
                }

                ConnectionMode.BYOK_OPENAI -> {
                    app.byokClient.processSession(settings, session, dao)
                }

                ConnectionMode.WEBHOOK -> {
                    app.webhookClient.send(settings, session, watchFile, phoneFile)
                    val refreshed = dao.getSession(sessionId) ?: session
                    dao.upsertSession(
                        refreshed.copy(
                            status = "completed",
                            syncStatus = "synced",
                            errorMessage = null,
                            updatedAtMs = System.currentTimeMillis(),
                        ),
                    )
                }
            }
            Result.success()
        } catch (e: HttpStatusException) {
            Log.e(TAG, "Upload HTTP error for $sessionId: ${e.message}")
            val retry = e.isRetryable && runAttemptCount < MAX_RETRY_ATTEMPTS
            val latest = dao.getSession(sessionId) ?: session
            dao.upsertSession(
                latest.copy(
                    syncStatus = if (retry) "pending_upload" else "failed",
                    errorMessage = e.message,
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
            if (retry) Result.retry() else Result.failure()
        } catch (e: IOException) {
            Log.w(TAG, "Transient network error uploading $sessionId: ${e.message}")
            val retry = runAttemptCount < MAX_RETRY_ATTEMPTS
            val latest = dao.getSession(sessionId) ?: session
            dao.upsertSession(
                latest.copy(
                    syncStatus = if (retry) "pending_upload" else "failed",
                    errorMessage = e.message ?: "Ошибка сети",
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
            if (retry) Result.retry() else Result.failure()
        } catch (e: Exception) {
            Log.e(TAG, "Unexpected error uploading $sessionId", e)
            val latest = dao.getSession(sessionId) ?: session
            dao.upsertSession(
                latest.copy(
                    syncStatus = "failed",
                    errorMessage = e.message ?: "Ошибка загрузки",
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
            Result.failure()
        }
    }

    companion object {
        private const val TAG = "UploadWorker"
        private const val KEY_SESSION_ID = "session_id"
        private const val MAX_RETRY_ATTEMPTS = 4

        fun enqueue(context: Context, sessionId: String) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()

            val request = OneTimeWorkRequestBuilder<UploadWorker>()
                .setConstraints(constraints)
                .setInputData(workDataOf(KEY_SESSION_ID to sessionId))
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
                .build()

            WorkManager.getInstance(context).enqueueUniqueWork(
                "upload_$sessionId",
                ExistingWorkPolicy.REPLACE,
                request,
            )
        }
    }
}
