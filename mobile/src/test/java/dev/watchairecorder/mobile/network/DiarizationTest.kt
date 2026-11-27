package dev.watchairecorder.mobile.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DiarizationTest {

    @Test
    fun `decodes session detail with multi-speaker utterances and overlap`() {
        val raw = """
            {
              "session_id": "550e8400-e29b-41d4-a716-446655440000",
              "status": "completed",
              "source_type": "duet",
              "started_at_ms": 1764192000000,
              "duration_sec": 12.5,
              "transcript": "[00:00] Alice: Let's ship today.\n[00:04] Speaker 2 (overlap): Agreed!",
              "utterances": [
                {
                  "speaker_id": "SPEAKER_00",
                  "speaker_name": "Alice",
                  "start_sec": 0.0,
                  "end_sec": 4.6,
                  "text": "Let's ship today.",
                  "is_overlap": false
                },
                {
                  "speaker_id": "SPEAKER_01",
                  "speaker_name": "Speaker 2",
                  "start_sec": 4.2,
                  "end_sec": 8.1,
                  "text": "Agreed!",
                  "is_overlap": true
                }
              ],
              "speakers": [
                { "speaker_id": "SPEAKER_00", "display_name": "Alice", "talk_time_sec": 4.6 },
                { "speaker_id": "SPEAKER_01", "display_name": "Speaker 2", "talk_time_sec": 3.9 }
              ]
            }
        """.trimIndent()

        val detail = ApiJson.decodeFromString(RemoteSessionDetail.serializer(), raw)
        assertEquals(2, detail.utterances.size)
        assertEquals(2, detail.speakers.size)
        assertFalse(detail.utterances[0].isOverlap)
        assertTrue(detail.utterances[1].isOverlap)
        assertEquals("Alice", detail.speakers[0].displayName)
        assertFalse(detail.keepAudio)
    }

    @Test
    fun `keepAudio patch request and pinned session deserialize cleanly`() {
        val patchJson = ApiJson.encodeToString(
            KeepAudioPatchRequest.serializer(),
            KeepAudioPatchRequest(keepAudio = true),
        )
        assertTrue(patchJson.contains("\"keep_audio\":true"))

        val summaryJson = """
            {
              "session_id": "550e8400-e29b-41d4-a716-446655440000",
              "status": "completed",
              "source_type": "duet",
              "started_at_ms": 1764192000000,
              "keep_audio": true
            }
        """.trimIndent()
        val summary = ApiJson.decodeFromString(RemoteSessionSummary.serializer(), summaryJson)
        assertTrue(summary.keepAudio)
    }

    @Test
    fun `byok summary decodes diarized utterances and derives speakers when omitted`() {
        val wrapped = """
            ```json
            {
              "title": "Product Sync",
              "category": "meeting",
              "summary": "Discussed timeline.",
              "utterances": [
                {
                  "speaker_id": "SPEAKER_00",
                  "start_sec": 0.0,
                  "end_sec": 5.5,
                  "text": "First update.",
                  "is_overlap": false
                },
                {
                  "speaker_id": "SPEAKER_01",
                  "start_sec": 5.2,
                  "end_sec": 9.2,
                  "text": "Quick question.",
                  "is_overlap": true
                }
              ]
            }
            ```
        """.trimIndent()

        val parsed = ByokClient.decodeSummaryJson(wrapped)
        assertEquals("Product Sync", parsed.title)
        assertEquals(2, parsed.utterances.size)

        val derivedSpeakers = DiarizationHelper.deriveSpeakersFromUtterances(parsed.utterances)
        assertEquals(2, derivedSpeakers.size)
        assertEquals("Speaker 1", derivedSpeakers[0].displayName)
        assertEquals(5.5, derivedSpeakers[0].talkTimeSec, 0.01)
        assertEquals("Speaker 2", derivedSpeakers[1].displayName)
        assertEquals(4.0, derivedSpeakers[1].talkTimeSec, 0.01)

        val formatted = DiarizationHelper.formatTranscript(parsed.utterances, derivedSpeakers)
        assertTrue(formatted.contains("[00:00] Speaker 1: First update."))
        assertTrue(formatted.contains("[00:05] Speaker 2 (overlap): Quick question."))
    }

    @Test
    fun `applySpeakerRename updates matching utterances speakers and transcript`() {
        val utterances = listOf(
            TranscriptUtteranceDto("SPEAKER_00", "Speaker 1", 0.0, 3.0, "Hello", false),
            TranscriptUtteranceDto("SPEAKER_01", "Speaker 2", 3.1, 6.0, "Hi there", true),
            TranscriptUtteranceDto("SPEAKER_00", "Speaker 1", 6.5, 8.0, "Let's start", false),
        )
        val speakers = listOf(
            SpeakerInfoDto("SPEAKER_00", "Speaker 1", 4.5),
            SpeakerInfoDto("SPEAKER_01", "Speaker 2", 2.9),
        )

        val renamed = DiarizationHelper.applySpeakerRename(
            utterances = utterances,
            speakers = speakers,
            speakerId = "SPEAKER_00",
            newDisplayName = "  Pavel  ",
        )

        assertEquals("Pavel", renamed.speakers[0].displayName)
        assertEquals("Speaker 2", renamed.speakers[1].displayName)
        assertEquals("Pavel", renamed.utterances[0].speakerName)
        assertEquals("Speaker 2", renamed.utterances[1].speakerName)
        assertEquals("Pavel", renamed.utterances[2].speakerName)
        assertTrue(renamed.formattedTranscript.contains("[00:00] Pavel: Hello"))
        assertTrue(renamed.formattedTranscript.contains("[00:03] Speaker 2 (overlap): Hi there"))
    }

    @Test(expected = IllegalArgumentException::class)
    fun `applySpeakerRename rejects blank display name`() {
        DiarizationHelper.applySpeakerRename(
            utterances = emptyList(),
            speakers = listOf(SpeakerInfoDto("SPEAKER_00", "Speaker 1", 1.0)),
            speakerId = "SPEAKER_00",
            newDisplayName = "   ",
        )
    }
}
