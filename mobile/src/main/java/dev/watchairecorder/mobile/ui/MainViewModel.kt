package dev.watchairecorder.mobile.ui

import android.app.Application
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.Wearable
import dev.watchairecorder.mobile.WatchAiApp
import dev.watchairecorder.mobile.data.local.SessionWithTasks
import dev.watchairecorder.mobile.data.local.TaskEntity
import dev.watchairecorder.mobile.data.settings.ConnectionMode
import dev.watchairecorder.mobile.data.settings.ConnectionSettings
import dev.watchairecorder.mobile.network.ApiJson
import dev.watchairecorder.mobile.network.DiarizationHelper
import dev.watchairecorder.mobile.network.SpeakerInfoDto
import dev.watchairecorder.mobile.network.TranscriptUtteranceDto
import dev.watchairecorder.mobile.recording.ActiveRecordingState
import dev.watchairecorder.mobile.recording.PhoneRecorderService
import dev.watchairecorder.mobile.recording.RecordingStateHolder
import dev.watchairecorder.mobile.wear.WatchPaths
import dev.watchairecorder.mobile.workers.UploadWorker
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.decodeFromString
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.UUID

data class DaySessionGroup(
    val dayLabel: String,
    val sessions: List<SessionWithTasks>,
)

class MainViewModel(application: Application) : AndroidViewModel(application) {

    private val app = application as WatchAiApp
    private val dao = app.database.recordingDao()

    private val _searchQuery = MutableStateFlow("")
    val searchQuery: StateFlow<String> = _searchQuery.asStateFlow()

    private val _isSyncing = MutableStateFlow(false)
    val isSyncing: StateFlow<Boolean> = _isSyncing.asStateFlow()

    private val _statusBanner = MutableStateFlow<String?>(null)
    val statusBanner: StateFlow<String?> = _statusBanner.asStateFlow()

    private val _healthCheckStatus = MutableStateFlow<String?>(null)
    val healthCheckStatus: StateFlow<String?> = _healthCheckStatus.asStateFlow()

    private val _watchNodeStatus = MutableStateFlow("Не проверялось")
    val watchNodeStatus: StateFlow<String> = _watchNodeStatus.asStateFlow()

    val settings: StateFlow<ConnectionSettings> = app.settingsRepository.settings
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), ConnectionSettings())

    val activeRecording: StateFlow<ActiveRecordingState?> = RecordingStateHolder.activeRecording

    @OptIn(ExperimentalCoroutinesApi::class)
    val groupedSessions: StateFlow<List<DaySessionGroup>> = _searchQuery
        .flatMapLatest { query ->
            val trimmed = query.trim()
            if (trimmed.isEmpty()) {
                dao.observeAllSessionsWithTasks()
            } else {
                dao.searchSessionsWithTasks(trimmed)
            }
        }
        .map(::groupByDay)
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    fun observeSession(sessionId: String): Flow<SessionWithTasks?> =
        dao.observeSessionWithTasks(sessionId)

    fun updateSearchQuery(query: String) {
        _searchQuery.value = query
    }

    fun dismissBanner() {
        _statusBanner.value = null
    }

    fun updateSettings(transform: (ConnectionSettings) -> ConnectionSettings) {
        viewModelScope.launch {
            app.settingsRepository.update(transform)
        }
    }

    fun startStandalonePhoneRecording() {
        val sessionId = UUID.randomUUID().toString()
        val startedAtMs = System.currentTimeMillis()
        val intent = PhoneRecorderService.startIntent(
            context = app,
            sessionId = sessionId,
            startedAtMs = startedAtMs,
            standalonePhone = true,
        )
        ContextCompat.startForegroundService(app, intent)
    }

    fun stopActivePhoneRecording() {
        val current = activeRecording.value ?: return
        app.startService(
            PhoneRecorderService.stopIntent(
                context = app,
                sessionId = current.sessionId,
            ),
        )
    }

    fun refreshAll() {
        viewModelScope.launch(Dispatchers.IO) {
            if (_isSyncing.value) return@launch
            _isSyncing.value = true
            try {
                // Retry any pending/failed uploads
                val pending = dao.getPendingUploadSessions()
                pending.forEach { UploadWorker.enqueue(app, it.sessionId) }

                val cfg = app.settingsRepository.settings.first()
                if (cfg.connectionMode == ConnectionMode.SELF_HOSTED && cfg.isConfigured()) {
                    val serverUrl = cfg.normalizedServerUrl()
                    val page = app.selfHostedClient.listSessions(serverUrl, cfg.bearerToken, limit = 50)
                    for (item in page.items) {
                        val local = dao.getSession(item.sessionId)
                        val needsDetail = local == null ||
                            local.status != item.status ||
                            local.keepAudio != item.keepAudio ||
                            (item.status == "completed" && local.transcript == null)
                        if (needsDetail) {
                            runCatching {
                                app.selfHostedClient.syncSessionDetailToRoom(
                                    serverUrl = serverUrl,
                                    bearerToken = cfg.bearerToken,
                                    sessionId = item.sessionId,
                                    dao = dao,
                                )
                            }
                        }
                    }
                }
            } catch (e: Exception) {
                _statusBanner.value = "Ошибка синхронизации: ${e.message}"
            } finally {
                _isSyncing.value = false
            }
        }
    }

    fun refreshSession(sessionId: String) {
        viewModelScope.launch(Dispatchers.IO) {
            val cfg = app.settingsRepository.settings.first()
            if (cfg.connectionMode != ConnectionMode.SELF_HOSTED || !cfg.isConfigured()) return@launch
            runCatching {
                app.selfHostedClient.syncSessionDetailToRoom(
                    serverUrl = cfg.normalizedServerUrl(),
                    bearerToken = cfg.bearerToken,
                    sessionId = sessionId,
                    dao = dao,
                )
            }
        }
    }

    fun reprocessSession(sessionId: String) {
        viewModelScope.launch(Dispatchers.IO) {
            val cfg = app.settingsRepository.settings.first()
            when (cfg.connectionMode) {
                ConnectionMode.SELF_HOSTED -> {
                    if (!cfg.isConfigured()) return@launch
                    runCatching {
                        app.selfHostedClient.reprocessSession(
                            serverUrl = cfg.normalizedServerUrl(),
                            bearerToken = cfg.bearerToken,
                            sessionId = sessionId,
                            customPrompt = cfg.customSummaryPrompt,
                        )
                        val existing = dao.getSession(sessionId)
                        if (existing != null) {
                            dao.upsertSession(
                                existing.copy(
                                    status = "queued",
                                    errorMessage = null,
                                    updatedAtMs = System.currentTimeMillis(),
                                ),
                            )
                        }
                    }.onFailure { err ->
                        _statusBanner.value = "Ошибка повторной обработки: ${err.message}"
                    }
                }
                ConnectionMode.BYOK_OPENAI, ConnectionMode.WEBHOOK -> {
                    UploadWorker.enqueue(app, sessionId)
                }
            }
        }
    }

    fun retryUpload(sessionId: String) {
        viewModelScope.launch(Dispatchers.IO) {
            val existing = dao.getSession(sessionId)
            val hasWatchLocal = existing?.watchAudioPath?.let(::File)?.exists() == true
            val hasPhoneLocal = existing?.phoneAudioPath?.let(::File)?.exists() == true
            val hasAnyRemote = existing != null && (
                existing.syncStatus == "synced" ||
                    existing.remoteAudioWatchUrl != null ||
                    existing.remoteAudioPhoneUrl != null ||
                    existing.remoteAudioMixUrl != null
                )
            val cfg = app.settingsRepository.settings.first()
            if (!hasWatchLocal && !hasPhoneLocal && hasAnyRemote &&
                cfg.connectionMode == ConnectionMode.SELF_HOSTED && cfg.isConfigured()
            ) {
                reprocessSession(sessionId)
            } else {
                UploadWorker.enqueue(app, sessionId)
            }
        }
    }

    fun toggleKeepAudio(sessionId: String, keepAudio: Boolean) {
        viewModelScope.launch(Dispatchers.IO) {
            val existing = dao.getSession(sessionId) ?: return@launch
            dao.upsertSession(
                existing.copy(
                    keepAudio = keepAudio,
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )
            val cfg = app.settingsRepository.settings.first()
            if (cfg.connectionMode == ConnectionMode.SELF_HOSTED && cfg.isConfigured()) {
                runCatching {
                    val updated = app.selfHostedClient.setKeepAudio(
                        serverUrl = cfg.normalizedServerUrl(),
                        bearerToken = cfg.bearerToken,
                        sessionId = sessionId,
                        keepAudio = keepAudio,
                    )
                    app.selfHostedClient.persistDetail(updated, dao)
                }.onFailure { err ->
                    dao.upsertSession(
                        existing.copy(
                            keepAudio = !keepAudio,
                            updatedAtMs = System.currentTimeMillis(),
                        ),
                    )
                    _statusBanner.value = "Не удалось изменить защиту аудио: ${err.message}"
                }
            }
        }
    }

    fun toggleTaskDone(sessionId: String, task: TaskEntity) {
        val newDone = !task.done
        viewModelScope.launch(Dispatchers.IO) {
            dao.updateTaskDone(task.id, newDone)
            val cfg = app.settingsRepository.settings.first()
            if (cfg.connectionMode == ConnectionMode.SELF_HOSTED && cfg.isConfigured()) {
                runCatching {
                    app.selfHostedClient.patchTaskDone(
                        serverUrl = cfg.normalizedServerUrl(),
                        bearerToken = cfg.bearerToken,
                        sessionId = sessionId,
                        taskIndex = task.taskIndex,
                        done = newDone,
                    )
                }
            }
        }
    }

    fun renameSpeaker(sessionId: String, speakerId: String, displayName: String) {
        val trimmed = displayName.trim()
        if (trimmed.isEmpty()) return
        viewModelScope.launch(Dispatchers.IO) {
            val existing = dao.getSession(sessionId) ?: return@launch
            val currentUtterances = decodeUtterances(existing.utterancesJson)
            val currentSpeakers = decodeSpeakers(existing.speakersJson)
            val renamed = DiarizationHelper.applySpeakerRename(
                utterances = currentUtterances,
                speakers = currentSpeakers,
                speakerId = speakerId,
                newDisplayName = trimmed,
            )
            dao.upsertSession(
                existing.copy(
                    utterancesJson = ApiJson.encodeToString(
                        kotlinx.serialization.builtins.ListSerializer(TranscriptUtteranceDto.serializer()),
                        renamed.utterances,
                    ),
                    speakersJson = ApiJson.encodeToString(
                        kotlinx.serialization.builtins.ListSerializer(SpeakerInfoDto.serializer()),
                        renamed.speakers,
                    ),
                    speakersCount = renamed.speakers.size,
                    transcript = renamed.formattedTranscript.ifBlank { existing.transcript },
                    updatedAtMs = System.currentTimeMillis(),
                ),
            )

            val cfg = app.settingsRepository.settings.first()
            if (cfg.connectionMode == ConnectionMode.SELF_HOSTED && cfg.isConfigured()) {
                runCatching {
                    val updatedRemote = app.selfHostedClient.renameSpeaker(
                        serverUrl = cfg.normalizedServerUrl(),
                        bearerToken = cfg.bearerToken,
                        sessionId = sessionId,
                        speakerId = speakerId,
                        displayName = trimmed,
                    )
                    app.selfHostedClient.persistDetail(updatedRemote, dao)
                }.onFailure { err ->
                    _statusBanner.value = "Сохранено локально; не удалось обновить на сервере: ${err.message}"
                }
            }
        }
    }

    fun deleteSession(sessionId: String, onDeleted: () -> Unit = {}) {
        viewModelScope.launch(Dispatchers.IO) {
            val existing = dao.getSession(sessionId)
            existing?.watchAudioPath?.let { File(it).delete() }
            existing?.phoneAudioPath?.let { File(it).delete() }
            existing?.mixAudioPath?.let { File(it).delete() }
            dao.deleteSession(sessionId)
            launch(Dispatchers.Main) { onDeleted() }
        }
    }

    fun testSelfHostedConnection() {
        viewModelScope.launch(Dispatchers.IO) {
            val cfg = app.settingsRepository.settings.first()
            if (!ConnectionSettings.isValidHttpUrl(cfg.normalizedServerUrl())) {
                _healthCheckStatus.value = "Введите корректный URL (http:// или https://)"
                return@launch
            }
            _healthCheckStatus.value = "Проверка..."
            val result = app.selfHostedClient.testHealth(cfg.normalizedServerUrl(), cfg.bearerToken)
            _healthCheckStatus.value = result.fold(
                onSuccess = { health ->
                    val diarizer = health.diarizationBackend.ifBlank { "auto" }
                    "Подключено: ${health.status} (v${health.version}, Whisper=${health.whisperBackend}, Спикеры=$diarizer, LLM=${health.llmBackend})"
                },
                onFailure = { err ->
                    "Ошибка подключения: ${err.message}"
                },
            )
        }
    }

    fun checkWatchConnection() {
        viewModelScope.launch(Dispatchers.IO) {
            _watchNodeStatus.value = "Проверка..."
            runCatching {
                val capInfo = Wearable.getCapabilityClient(app)
                    .getCapability(WatchPaths.CAPABILITY_WATCH, CapabilityClient.FILTER_REACHABLE)
                    .await()
                val capableNodes = capInfo.nodes
                if (capableNodes.isNotEmpty()) {
                    "Часы готовы: ${capableNodes.joinToString { it.displayName }}"
                } else {
                    val connected = Wearable.getNodeClient(app).connectedNodes.await()
                    if (connected.isNotEmpty()) {
                        "Устройство подключено (приложение Watch AI не найдено): ${connected.joinToString { it.displayName }}"
                    } else {
                        "Часы Wear OS не подключены"
                    }
                }
            }.onSuccess { msg ->
                _watchNodeStatus.value = msg
            }.onFailure { err ->
                _watchNodeStatus.value = "Ошибка Wearable API: ${err.message}"
            }
        }
    }

    private fun groupByDay(list: List<SessionWithTasks>): List<DaySessionGroup> {
        val zone = ZoneId.systemDefault()
        val today = LocalDate.now(zone)
        val yesterday = today.minusDays(1)
        val ruLocale = Locale.forLanguageTag("ru")
        val formatter = DateTimeFormatter.ofPattern("d MMM yyyy, EEE", ruLocale)

        return list
            .groupBy { item ->
                Instant.ofEpochMilli(item.session.startedAtMs).atZone(zone).toLocalDate()
            }
            .toSortedMap(compareByDescending { it })
            .map { (date, items) ->
                val label = when (date) {
                    today -> "Сегодня"
                    yesterday -> "Вчера"
                    else -> date.format(formatter)
                }
                DaySessionGroup(
                    dayLabel = label,
                    sessions = items.sortedByDescending { it.session.startedAtMs },
                )
            }
    }

    companion object {
        fun decodeStringList(jsonArrayStr: String): List<String> =
            runCatching { ApiJson.decodeFromString<List<String>>(jsonArrayStr) }
                .getOrDefault(emptyList())

        fun decodeUtterances(jsonArrayStr: String): List<TranscriptUtteranceDto> =
            runCatching { ApiJson.decodeFromString<List<TranscriptUtteranceDto>>(jsonArrayStr) }
                .getOrDefault(emptyList())

        fun decodeSpeakers(jsonArrayStr: String): List<SpeakerInfoDto> =
            runCatching { ApiJson.decodeFromString<List<SpeakerInfoDto>>(jsonArrayStr) }
                .getOrDefault(emptyList())
    }
}
