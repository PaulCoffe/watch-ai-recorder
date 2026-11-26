package dev.watchairecorder.mobile.network

import android.util.Base64
import dev.watchairecorder.mobile.data.local.RecordingDao
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.data.local.TaskEntity
import dev.watchairecorder.mobile.data.settings.ByokProvider
import dev.watchairecorder.mobile.data.settings.ConnectionSettings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.util.Locale

class ByokClient(private val client: OkHttpClient) {

    @Serializable
    private data class VerboseSegment(
        val start: Double = 0.0,
        val end: Double = 0.0,
        val text: String = "",
    )

    @Serializable
    private data class TranscriptionResp(
        val text: String = "",
        val segments: List<VerboseSegment> = emptyList(),
    )

    suspend fun processSession(
        settings: ConnectionSettings,
        session: SessionEntity,
        dao: RecordingDao,
    ) = withContext(Dispatchers.IO) {
        val selectedFile = selectBestLocalTrack(session)
            ?: throw IllegalStateException("No local audio file available for BYOK processing")
        val selectedTrackName = when (selectedFile.absolutePath) {
            session.phoneAudioPath -> "phone"
            else -> "watch"
        }

        val apiKey = settings.byokApiKey.trim()
        require(apiKey.isNotBlank()) { "BYOK API key is empty" }

        val (rawTranscript, summaryResult) = if (
            settings.byokProvider == ByokProvider.GEMINI &&
            settings.normalizedByokBaseUrl().contains("generativelanguage.googleapis.com")
        ) {
            processViaNativeGemini(
                baseUrl = settings.normalizedByokBaseUrl(),
                apiKey = apiKey,
                model = settings.byokLlmModel.ifBlank { ByokProvider.GEMINI.defaultLlmModel },
                prompt = settings.customSummaryPrompt,
                audioFile = selectedFile,
            )
        } else {
            val baseUrl = settings.normalizedByokBaseUrl()
            val stt = transcribeOpenAiCompatible(
                baseUrl = baseUrl,
                apiKey = apiKey,
                model = settings.byokSttModel.ifBlank { settings.byokProvider.defaultSttModel },
                audioFile = selectedFile,
            )
            val summary = summarizeOpenAiCompatible(
                baseUrl = baseUrl,
                apiKey = apiKey,
                model = settings.byokLlmModel.ifBlank { settings.byokProvider.defaultLlmModel },
                prompt = settings.customSummaryPrompt,
                stt = stt,
            )
            stt.text.trim() to summary
        }

        val utterances = summaryResult.utterances
        val speakers = if (summaryResult.speakers.isNotEmpty()) {
            summaryResult.speakers
        } else {
            DiarizationHelper.deriveSpeakersFromUtterances(utterances)
        }
        val finalTranscript = when {
            utterances.isNotEmpty() -> DiarizationHelper.formatTranscript(utterances, speakers)
            !summaryResult.transcript.isNullOrBlank() -> summaryResult.transcript
            else -> rawTranscript
        }

        val now = System.currentTimeMillis()
        val isNoise = summaryResult.category.equals("noise", ignoreCase = true) ||
            (finalTranscript.isBlank() && utterances.isEmpty())

        dao.upsertSession(
            session.copy(
                selectedTrack = selectedTrackName,
                status = if (isNoise) "filtered_noise" else "completed",
                syncStatus = "synced",
                title = summaryResult.title?.takeIf { it.isNotBlank() } ?: "Voice Recording",
                category = summaryResult.category?.lowercase() ?: if (isNoise) "noise" else "note",
                summary = summaryResult.summary,
                keyDecisionsJson = ApiJson.encodeToString(summaryResult.keyDecisions),
                tagsJson = ApiJson.encodeToString(summaryResult.tags),
                utterancesJson = ApiJson.encodeToString(utterances),
                speakersJson = ApiJson.encodeToString(speakers),
                speakersCount = speakers.size,
                transcript = finalTranscript,
                errorMessage = null,
                updatedAtMs = now,
            ),
        )
        val tasks = summaryResult.actionItems.mapIndexed { idx, item ->
            TaskEntity(
                sessionId = session.sessionId,
                taskIndex = idx,
                text = item.text,
                done = item.done,
            )
        }
        dao.replaceTasksForSession(session.sessionId, tasks)
    }

    private fun selectBestLocalTrack(session: SessionEntity): File? {
        val phoneFile = session.phoneAudioPath?.let(::File)?.takeIf { it.exists() && it.length() > 0L }
        val watchFile = session.watchAudioPath?.let(::File)?.takeIf { it.exists() && it.length() > 0L }
        return if (phoneFile != null && !session.inPocket) {
            phoneFile
        } else {
            watchFile ?: phoneFile
        }
    }

    private fun transcribeOpenAiCompatible(
        baseUrl: String,
        apiKey: String,
        model: String,
        audioFile: File,
    ): TranscriptionResp {
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart(
                "file",
                audioFile.name,
                audioFile.asRequestBody("audio/mp4".toMediaType()),
            )
            .addFormDataPart("model", model)
            .addFormDataPart("response_format", "verbose_json")
            .build()

        val request = Request.Builder()
            .url("$baseUrl/audio/transcriptions")
            .header("Authorization", "Bearer $apiKey")
            .post(body)
            .build()

        client.newCall(request).execute().use { response ->
            val raw = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw HttpStatusException(response.code, raw.take(300))
            }
            return ApiJson.decodeFromString(TranscriptionResp.serializer(), raw)
        }
    }

    private fun summarizeOpenAiCompatible(
        baseUrl: String,
        apiKey: String,
        model: String,
        prompt: String,
        stt: TranscriptionResp,
    ): ByokSummaryJson {
        if (stt.text.isBlank() && stt.segments.isEmpty()) {
            return ByokSummaryJson(
                title = "Silent / Ambient Clip",
                category = "noise",
                summary = "No intelligible speech detected.",
            )
        }

        val timedInput = if (stt.segments.isNotEmpty()) {
            stt.segments.joinToString("\n") { seg ->
                "[${"%.2f".format(Locale.US, seg.start)} - ${"%.2f".format(Locale.US, seg.end)}] ${seg.text.trim()}"
            }
        } else {
            stt.text.trim()
        }

        val diarizationInstruction = "$prompt\n" +
            "Also include \"utterances\": array of {\"speaker_id\": \"SPEAKER_00\", " +
            "\"speaker_name\": \"Speaker 1\", \"start_sec\": number, \"end_sec\": number, " +
            "\"text\": string, \"is_overlap\": boolean} attributing speakers and any interruptions."

        val requestBody = buildJsonObject {
            put("model", model)
            put("temperature", 0.2)
            put("response_format", buildJsonObject { put("type", "json_object") })
            put(
                "messages",
                buildJsonArray {
                    add(
                        buildJsonObject {
                            put("role", "system")
                            put("content", diarizationInstruction)
                        },
                    )
                    add(
                        buildJsonObject {
                            put("role", "user")
                            put("content", "Transcript segments:\n$timedInput")
                        },
                    )
                },
            )
        }.toString()

        val request = Request.Builder()
            .url("$baseUrl/chat/completions")
            .header("Authorization", "Bearer $apiKey")
            .post(requestBody.toRequestBody("application/json".toMediaType()))
            .build()

        client.newCall(request).execute().use { response ->
            val raw = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw HttpStatusException(response.code, raw.take(300))
            }
            val root = ApiJson.parseToJsonElement(raw).jsonObject
            val content = root["choices"]
                ?.jsonArray
                ?.firstOrNull()
                ?.jsonObject
                ?.get("message")
                ?.jsonObject
                ?.get("content")
                ?.jsonPrimitive
                ?.contentOrNull
                .orEmpty()
            return decodeSummaryJson(content)
        }
    }

    private fun processViaNativeGemini(
        baseUrl: String,
        apiKey: String,
        model: String,
        prompt: String,
        audioFile: File,
    ): Pair<String, ByokSummaryJson> {
        val audioBytes = audioFile.readBytes()
        val encodedAudio = Base64.encodeToString(audioBytes, Base64.NO_WRAP)
        val combinedInstruction =
            "$prompt\nPerform multi-speaker diarization with timestamps and overlapping speech. " +
                "Include \"transcript\" (string), \"utterances\" (array of {\"speaker_id\": \"SPEAKER_00\", " +
                "\"speaker_name\": \"Speaker 1\", \"start_sec\": number, \"end_sec\": number, " +
                "\"text\": string, \"is_overlap\": boolean}), and \"speakers\" (array of " +
                "{\"speaker_id\": string, \"display_name\": string, \"talk_time_sec\": number})."

        val payload = buildJsonObject {
            put(
                "contents",
                buildJsonArray {
                    add(
                        buildJsonObject {
                            put(
                                "parts",
                                buildJsonArray {
                                    add(buildJsonObject { put("text", combinedInstruction) })
                                    add(
                                        buildJsonObject {
                                            put(
                                                "inline_data",
                                                buildJsonObject {
                                                    put("mime_type", "audio/mp4")
                                                    put("data", encodedAudio)
                                                },
                                            )
                                        },
                                    )
                                },
                            )
                        },
                    )
                },
            )
            put(
                "generationConfig",
                buildJsonObject {
                    put("responseMimeType", "application/json")
                },
            )
        }.toString()

        val cleanBase = baseUrl.removeSuffix("/openai").trimEnd('/')
        val request = Request.Builder()
            .url("$cleanBase/models/$model:generateContent")
            .header("x-goog-api-key", apiKey)
            .post(payload.toRequestBody("application/json".toMediaType()))
            .build()

        client.newCall(request).execute().use { response ->
            val raw = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw HttpStatusException(response.code, raw.take(300))
            }
            val root = ApiJson.parseToJsonElement(raw).jsonObject
            val text = root["candidates"]
                ?.jsonArray
                ?.firstOrNull()
                ?.jsonObject
                ?.get("content")
                ?.jsonObject
                ?.get("parts")
                ?.jsonArray
                ?.firstOrNull()
                ?.jsonObject
                ?.get("text")
                ?.jsonPrimitive
                ?.contentOrNull
                .orEmpty()

            val cleaned = stripCodeFences(text)
            val parsedObj = runCatching { ApiJson.parseToJsonElement(cleaned).jsonObject }.getOrNull()
            val transcript = parsedObj?.get("transcript")?.jsonPrimitive?.contentOrNull.orEmpty()
            val summary = decodeSummaryJson(cleaned)
            return transcript to summary
        }
    }

    companion object {
        fun decodeSummaryJson(rawContent: String): ByokSummaryJson {
            val cleaned = stripCodeFences(rawContent)
            return runCatching {
                ApiJson.decodeFromString(ByokSummaryJson.serializer(), cleaned)
            }.getOrElse {
                ByokSummaryJson(
                    title = "Voice Note",
                    category = "note",
                    summary = cleaned.take(500),
                )
            }
        }

        private fun stripCodeFences(raw: String): String {
            val trimmed = raw.trim()
            if (!trimmed.startsWith("```")) return trimmed
            return trimmed
                .removePrefix("```json")
                .removePrefix("```")
                .removeSuffix("```")
                .trim()
        }
    }
}
