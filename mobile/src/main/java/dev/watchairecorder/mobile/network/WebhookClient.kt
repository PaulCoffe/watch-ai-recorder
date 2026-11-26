package dev.watchairecorder.mobile.network

import android.os.Build
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.data.settings.ConnectionSettings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import java.io.File

class WebhookClient(private val client: OkHttpClient) {

    suspend fun send(
        settings: ConnectionSettings,
        session: SessionEntity,
        watchFile: File?,
        phoneFile: File?,
    ) = withContext(Dispatchers.IO) {
        val url = settings.webhookUrl.trim()
        require(ConnectionSettings.isValidHttpUrl(url)) { "Invalid Webhook URL" }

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
            customPrompt = settings.customSummaryPrompt.takeIf { it.isNotBlank() },
            deviceInfo = DeviceInfoJson(
                watchModel = "WearOS",
                phoneModel = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
            ),
        )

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
        multipart.addFormDataPart("metadata_json", ApiJson.encodeToString(metadata))
        if (settings.webhookIncludeTranscript && !session.transcript.isNullOrBlank()) {
            multipart.addFormDataPart("transcript", session.transcript)
        }

        val reqBuilder = Request.Builder()
            .url(url)
            .post(multipart.build())

        if (settings.webhookHeaderName.isNotBlank() && settings.webhookHeaderValue.isNotBlank()) {
            reqBuilder.header(settings.webhookHeaderName.trim(), settings.webhookHeaderValue.trim())
        }

        client.newCall(reqBuilder.build()).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw HttpStatusException(response.code, body.take(300))
            }
        }
    }
}
