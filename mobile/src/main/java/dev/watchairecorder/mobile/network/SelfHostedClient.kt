package dev.watchairecorder.mobile.network

import android.os.Build
import dev.watchairecorder.mobile.data.local.RecordingDao
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.data.local.TaskEntity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File

class SelfHostedClient(private val client: OkHttpClient) {

    suspend fun testHealth(serverUrl: String, bearerToken: String): Result<HealthResponse> =
        withContext(Dispatchers.IO) {
            runCatching {
                val base = serverUrl.trim().trimEnd('/')
                val request = Request.Builder()
                    .url("$base/api/v1/health")
                    .applyAuth(bearerToken)
                    .get()
                    .build()
                executeJson(request) { body ->
                    ApiJson.decodeFromString(HealthResponse.serializer(), body)
                }
            }
        }

    suspend fun uploadRecording(
        serverUrl: String,
        bearerToken: String,
        session: SessionEntity,
        customPrompt: String?,
        watchFile: File?,
        phoneFile: File?,
    ): UploadResponse = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val metadata = UploadMetadataJson(
            sessionId = session.sessionId,
            startedAtMs = session.startedAtMs,
            stoppedAtMs = session.stoppedAtMs,
            sourceType = session.sourceType,
            watchSampleRate = 16000,
            phoneSampleRate = if (phoneFile != null) 48000 else null,
            inPocket = session.inPocket,
            isFlatFaceDown = session.isFlatFaceDown,
            lux = session.lux,
            proximityCm = session.proximityCm,
            accelZ = session.accelZ,
            recordingMode = session.recordingMode,
            customPrompt = customPrompt?.takeIf { it.isNotBlank() },
            deviceInfo = DeviceInfoJson(
                watchModel = "WearOS",
                phoneModel = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
            ),
        )
        val metadataJson = ApiJson.encodeToString(metadata)

        val multipart = MultipartBody.Builder().setType(MultipartBody.FORM)
        if (watchFile != null && watchFile.exists() && watchFile.length() > 0L) {
            multipart.addFormDataPart(
                "watch_audio",
                watchFile.name,
                watchFile.asRequestBody("audio/mp4".toMediaType()),
            )
        }
        if (phoneFile != null && phoneFile.exists() && phoneFile.length() > 0L) {
            multipart.addFormDataPart(
                "phone_audio",
                phoneFile.name,
                phoneFile.asRequestBody("audio/mp4".toMediaType()),
            )
        }
        multipart.addFormDataPart("metadata_json", metadataJson)

        val request = Request.Builder()
            .url("$base/api/v1/recordings/upload")
            .applyAuth(bearerToken)
            .post(multipart.build())
            .build()

        executeJson(request) { body ->
            ApiJson.decodeFromString(UploadResponse.serializer(), body)
        }
    }

    suspend fun listSessions(
        serverUrl: String,
        bearerToken: String,
        limit: Int = 50,
        offset: Int = 0,
    ): RemoteSessionsPage = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val request = Request.Builder()
            .url("$base/api/v1/sessions?limit=$limit&offset=$offset")
            .applyAuth(bearerToken)
            .get()
            .build()
        executeJson(request) { body ->
            ApiJson.decodeFromString(RemoteSessionsPage.serializer(), body)
        }
    }

    suspend fun getSession(
        serverUrl: String,
        bearerToken: String,
        sessionId: String,
    ): RemoteSessionDetail = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val request = Request.Builder()
            .url("$base/api/v1/sessions/$sessionId")
            .applyAuth(bearerToken)
            .get()
            .build()
        executeJson(request) { body ->
            ApiJson.decodeFromString(RemoteSessionDetail.serializer(), body)
        }
    }

    suspend fun reprocessSession(
        serverUrl: String,
        bearerToken: String,
        sessionId: String,
        customPrompt: String? = null,
    ) = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val payload = ApiJson.encodeToString(ReprocessRequest(customPrompt?.takeIf { it.isNotBlank() }))
        val request = Request.Builder()
            .url("$base/api/v1/sessions/$sessionId/reprocess")
            .applyAuth(bearerToken)
            .post(payload.toRequestBody("application/json".toMediaType()))
            .build()
        executeJson(request) { Unit }
    }

    suspend fun patchTaskDone(
        serverUrl: String,
        bearerToken: String,
        sessionId: String,
        taskIndex: Int,
        done: Boolean,
    ) = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val payload = ApiJson.encodeToString(PatchTaskRequest(done))
        val request = Request.Builder()
            .url("$base/api/v1/sessions/$sessionId/tasks/$taskIndex")
            .applyAuth(bearerToken)
            .patch(payload.toRequestBody("application/json".toMediaType()))
            .build()
        executeJson(request) { Unit }
    }

    suspend fun renameSpeaker(
        serverUrl: String,
        bearerToken: String,
        sessionId: String,
        speakerId: String,
        displayName: String,
    ): RemoteSessionDetail = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val payload = ApiJson.encodeToString(
            SpeakerRenameRequest(speakerId = speakerId, displayName = displayName.trim()),
        )
        val request = Request.Builder()
            .url("$base/api/v1/sessions/$sessionId/speakers")
            .applyAuth(bearerToken)
            .patch(payload.toRequestBody("application/json".toMediaType()))
            .build()
        executeJson(request) { body ->
            ApiJson.decodeFromString(RemoteSessionDetail.serializer(), body)
        }
    }

    suspend fun setKeepAudio(
        serverUrl: String,
        bearerToken: String,
        sessionId: String,
        keepAudio: Boolean,
    ): RemoteSessionDetail = withContext(Dispatchers.IO) {
        val base = serverUrl.trim().trimEnd('/')
        val payload = ApiJson.encodeToString(KeepAudioPatchRequest(keepAudio = keepAudio))
        val request = Request.Builder()
            .url("$base/api/v1/sessions/$sessionId/pin")
            .applyAuth(bearerToken)
            .patch(payload.toRequestBody("application/json".toMediaType()))
            .build()
        executeJson(request) { body ->
            ApiJson.decodeFromString(RemoteSessionDetail.serializer(), body)
        }
    }

    suspend fun syncSessionDetailToRoom(
        serverUrl: String,
        bearerToken: String,
        sessionId: String,
        dao: RecordingDao,
    ): RemoteSessionDetail {
        val detail = getSession(serverUrl, bearerToken, sessionId)
        persistDetail(detail, dao)
        return detail
    }

    suspend fun persistDetail(detail: RemoteSessionDetail, dao: RecordingDao) {
        val existing = dao.getSession(detail.sessionId)
        val now = System.currentTimeMillis()
        dao.upsertSession(
            (existing ?: SessionEntity(
                sessionId = detail.sessionId,
                startedAtMs = detail.startedAtMs,
                createdAtMs = now,
            )).copy(
                startedAtMs = detail.startedAtMs,
                stoppedAtMs = detail.stoppedAtMs ?: existing?.stoppedAtMs,
                durationSec = detail.durationSec,
                sourceType = detail.sourceType,
                status = detail.status,
                syncStatus = "synced",
                selectedTrack = detail.audio?.selectedTrack ?: existing?.selectedTrack ?: "watch",
                title = detail.title,
                category = detail.category,
                summary = detail.summary,
                keyDecisionsJson = ApiJson.encodeToString(detail.keyDecisions),
                tagsJson = ApiJson.encodeToString(detail.tags),
                utterancesJson = ApiJson.encodeToString(detail.utterances),
                speakersJson = ApiJson.encodeToString(detail.speakers),
                speakersCount = detail.speakers.size,
                transcript = detail.transcript,
                language = detail.language,
                inPocket = detail.telemetry?.inPocket ?: existing?.inPocket ?: false,
                isFlatFaceDown = detail.telemetry?.isFlatFaceDown ?: existing?.isFlatFaceDown ?: false,
                lux = detail.telemetry?.lux ?: existing?.lux,
                proximityCm = detail.telemetry?.proximityCm ?: existing?.proximityCm,
                accelZ = detail.telemetry?.accelZ ?: existing?.accelZ,
                syncOffsetMs = detail.audio?.syncOffsetMs,
                watchSnrDb = detail.audio?.watchSnrDb,
                phoneSnrDb = detail.audio?.phoneSnrDb,
                phoneDiscardedReason = detail.audio?.phoneDiscardedReason,
                remoteAudioMixUrl = detail.audio?.mixUrl,
                remoteAudioWatchUrl = detail.audio?.watchUrl,
                remoteAudioPhoneUrl = detail.audio?.phoneUrl,
                keepAudio = detail.keepAudio,
                errorMessage = detail.errorMessage,
                updatedAtMs = now,
            ),
        )
        val taskEntities = detail.actionItems.mapIndexed { idx, item ->
            TaskEntity(
                sessionId = detail.sessionId,
                taskIndex = idx,
                text = item.text,
                done = item.done,
            )
        }
        dao.replaceTasksForSession(detail.sessionId, taskEntities)
    }

    private fun Request.Builder.applyAuth(bearerToken: String): Request.Builder {
        if (bearerToken.isNotBlank()) {
            header("Authorization", "Bearer ${bearerToken.trim()}")
        }
        return this
    }

    private inline fun <T> executeJson(request: Request, parse: (String) -> T): T {
        client.newCall(request).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw HttpStatusException(response.code, body.take(300))
            }
            return parse(body)
        }
    }
}
