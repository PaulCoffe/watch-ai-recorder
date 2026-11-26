package dev.watchairecorder.wear.state

import dev.watchairecorder.wear.protocol.WatchAckPayload
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingToggleDeciderTest {

    @Test
    fun `decide returns START when idle and outside debounce`() {
        val action = RecordingToggleDecider.decide(
            isCurrentlyRecording = false,
            lastToggleAtMs = 0L,
            nowMs = 1_000L,
        )
        assertEquals(ToggleAction.START, action)
    }

    @Test
    fun `decide returns STOP when recording and outside debounce`() {
        val action = RecordingToggleDecider.decide(
            isCurrentlyRecording = true,
            lastToggleAtMs = 1_000L,
            nowMs = 2_000L,
        )
        assertEquals(ToggleAction.STOP, action)
    }

    @Test
    fun `decide returns IGNORE_DEBOUNCE within 600ms window`() {
        val action = RecordingToggleDecider.decide(
            isCurrentlyRecording = true,
            lastToggleAtMs = 1_000L,
            nowMs = 1_450L,
        )
        assertEquals(ToggleAction.IGNORE_DEBOUNCE, action)
    }

    @Test
    fun `RecordingStateManager tracks toggle, start, stop, and ack transitions`() {
        val manager = RecordingStateManager()

        assertEquals(ToggleAction.START, manager.decideToggle(nowMs = 10_000L))
        assertEquals(ToggleAction.IGNORE_DEBOUNCE, manager.decideToggle(nowMs = 10_200L))

        manager.markStarted(sessionId = "sess-1", startedAtMs = 10_000L)
        assertTrue(manager.state.value.isRecording)
        assertEquals("sess-1", manager.state.value.activeSessionId)

        assertEquals(ToggleAction.STOP, manager.decideToggle(nowMs = 11_000L))

        val ack = WatchAckPayload(
            sessionId = "sess-1",
            ackFor = "start",
            status = "ok",
            phoneRecording = true,
            inPocket = false,
        )
        manager.onAckReceived(ack)
        assertEquals(ack, manager.state.value.lastAck)

        manager.markStopped()
        assertFalse(manager.state.value.isRecording)
        assertNull(manager.state.value.activeSessionId)
    }
}
