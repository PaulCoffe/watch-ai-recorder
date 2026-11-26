package dev.watchairecorder.wear.sync

import android.os.Build
import dev.watchairecorder.wear.data.PendingSession
import dev.watchairecorder.wear.data.WatchSettings
import dev.watchairecorder.wear.protocol.DeviceInfo
import dev.watchairecorder.wear.protocol.ProtocolJson
import dev.watchairecorder.wear.protocol.UploadMetadataJson
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import java.util.concurrent.TimeUnit

class StandaloneUploader(
    private val httpClient: OkHttpClient = defaultClient(),
) {

    fun upload(pending: PendingSession, settings: WatchSettings): Boolean {
        val baseUrl = settings.serverUrl.trim().trimEnd('/')
        if (!baseUrl.startsWith("http://") && !baseUrl.startsWith("https://")) {
            return false
        }
        if (!pending.audioFile.exists() || pending.audioFile.length() <= 0L) {
            return false
        }

        val metadata = UploadMetadataJson(
            sessionId = pending.header.sessionId,
            startedAtMs = pending.header.startedAtMs,
            stoppedAtMs = pending.header.stoppedAtMs,
            sourceType = "watch_only",
            watchSampleRate = pending.header.watchSampleRate,
            inPocket = false,
            isFlatFaceDown = false,
            recordingMode = "watch_only",
            deviceInfo = DeviceInfo(
                watchModel = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
            ),
        )
        val metadataJson = ProtocolJson.encodeToString(UploadMetadataJson.serializer(), metadata)

        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("metadata_json", metadataJson)
            .addFormDataPart(
                "watch_audio",
                "${pending.header.sessionId}.m4a",
                pending.audioFile.asRequestBody("audio/mp4".toMediaType()),
            )
            .build()

        val requestBuilder = Request.Builder()
            .url("$baseUrl/api/v1/recordings/upload")
            .post(body)

        if (settings.apiToken.isNotBlank()) {
            requestBuilder.header("Authorization", "Bearer ${settings.apiToken.trim()}")
        }

        return runCatching {
            httpClient.newCall(requestBuilder.build()).execute().use { response ->
                response.code == 200 || response.code == 202
            }
        }.getOrDefault(false)
    }

    companion object {
        private fun defaultClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(60, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .build()
    }
}
