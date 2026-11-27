package dev.watchairecorder.wear.state

import dev.watchairecorder.wear.protocol.WatchAckPayload
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

enum class ToggleAction {
    START,
    STOP,
    IGNORE_DEBOUNCE,
}

object RecordingToggleDecider {
    const val DEFAULT_DEBOUNCE_MS = 600L

    fun decide(
        isCurrentlyRecording: Boolean,
        lastToggleAtMs: Long,
        nowMs: Long,
        debounceMs: Long = DEFAULT_DEBOUNCE_MS,
    ): ToggleAction {
        if (lastToggleAtMs > 0L && (nowMs - lastToggleAtMs) in 0 until debounceMs) {
            return ToggleAction.IGNORE_DEBOUNCE
        }
        return if (isCurrentlyRecording) ToggleAction.STOP else ToggleAction.START
    }
}

data class RecorderUiState(
    val isRecording: Boolean = false,
    val activeSessionId: String? = null,
    val startedAtMs: Long? = null,
    val pendingCount: Int = 0,
    val lastAck: WatchAckPayload? = null,
    val lastError: String? = null,
)

class RecordingStateManager {
    private val _state = MutableStateFlow(RecorderUiState())
    val state: StateFlow<RecorderUiState> = _state.asStateFlow()

    @Volatile
    private var lastToggleAtMs: Long = 0L

    @Synchronized
    fun decideToggle(nowMs: Long, debounceMs: Long = RecordingToggleDecider.DEFAULT_DEBOUNCE_MS): ToggleAction {
        val action = RecordingToggleDecider.decide(
            isCurrentlyRecording = _state.value.isRecording,
            lastToggleAtMs = lastToggleAtMs,
            nowMs = nowMs,
            debounceMs = debounceMs,
        )
        if (action != ToggleAction.IGNORE_DEBOUNCE) {
            lastToggleAtMs = nowMs
        }
        return action
    }

    fun markStarted(sessionId: String, startedAtMs: Long) {
        _state.update {
            it.copy(
                isRecording = true,
                activeSessionId = sessionId,
                startedAtMs = startedAtMs,
                lastError = null,
            )
        }
    }

    fun markStopped() {
        _state.update {
            it.copy(
                isRecording = false,
                activeSessionId = null,
                startedAtMs = null,
            )
        }
    }

    fun updatePendingCount(count: Int) {
        _state.update { it.copy(pendingCount = count.coerceAtLeast(0)) }
    }

    fun onAckReceived(ack: WatchAckPayload) {
        _state.update {
            it.copy(
                lastAck = ack,
                lastError = if (ack.status == "error") ack.errorMessage ?: "Ошибка на телефоне" else it.lastError,
            )
        }
    }

    fun setError(message: String?) {
        _state.update { it.copy(lastError = message) }
    }
}
