package dev.watchairecorder.mobile.recording

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

data class ActiveRecordingState(
    val sessionId: String,
    val startedAtMs: Long,
    val isStandalonePhone: Boolean,
)

object RecordingStateHolder {
    private val _activeRecording = MutableStateFlow<ActiveRecordingState?>(null)
    val activeRecording: StateFlow<ActiveRecordingState?> = _activeRecording.asStateFlow()

    fun setRecording(state: ActiveRecordingState?) {
        _activeRecording.value = state
    }
}
