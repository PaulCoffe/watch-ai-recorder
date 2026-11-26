package dev.watchairecorder.mobile.network

import java.util.Locale
import kotlin.math.max
import kotlin.math.round

data class RenamedDiarizationResult(
    val utterances: List<TranscriptUtteranceDto>,
    val speakers: List<SpeakerInfoDto>,
    val formattedTranscript: String,
)

object DiarizationHelper {

    fun deriveSpeakersFromUtterances(
        utterances: List<TranscriptUtteranceDto>,
    ): List<SpeakerInfoDto> {
        if (utterances.isEmpty()) return emptyList()
        val order = linkedMapOf<String, Pair<String?, Double>>()
        for (u in utterances) {
            val prev = order[u.speakerId]
            val dur = max(0.0, u.endSec - u.startSec)
            val candidateName = prev?.first ?: u.speakerName?.takeIf { it.isNotBlank() }
            order[u.speakerId] = candidateName to ((prev?.second ?: 0.0) + dur)
        }
        return order.entries.mapIndexed { index, (speakerId, info) ->
            SpeakerInfoDto(
                speakerId = speakerId,
                displayName = info.first ?: "Speaker ${index + 1}",
                talkTimeSec = round(info.second * 10.0) / 10.0,
            )
        }
    }

    fun formatTimestampMmSs(seconds: Double): String {
        val totalSec = seconds.toInt().coerceAtLeast(0)
        val mins = totalSec / 60
        val secs = totalSec % 60
        return "%02d:%02d".format(Locale.US, mins, secs)
    }

    fun formatTranscript(
        utterances: List<TranscriptUtteranceDto>,
        speakers: List<SpeakerInfoDto>,
    ): String {
        val nameMap = speakers.associate { it.speakerId to it.displayName }
        return utterances.joinToString(separator = "\n") { u ->
            val label = nameMap[u.speakerId]
                ?: u.speakerName?.takeIf { it.isNotBlank() }
                ?: u.speakerId
            val overlapTag = if (u.isOverlap) " (overlap)" else ""
            "[${formatTimestampMmSs(u.startSec)}] $label$overlapTag: ${u.text.trim()}"
        }
    }

    fun applySpeakerRename(
        utterances: List<TranscriptUtteranceDto>,
        speakers: List<SpeakerInfoDto>,
        speakerId: String,
        newDisplayName: String,
    ): RenamedDiarizationResult {
        val cleanName = newDisplayName.trim()
        require(cleanName.isNotEmpty()) { "Speaker display name cannot be blank" }

        val baseSpeakers = if (speakers.isNotEmpty()) speakers else deriveSpeakersFromUtterances(utterances)
        var found = false
        val updatedSpeakers = baseSpeakers.map { sp ->
            if (sp.speakerId == speakerId) {
                found = true
                sp.copy(displayName = cleanName)
            } else {
                sp
            }
        }.let { list ->
            if (found) list else list + SpeakerInfoDto(speakerId = speakerId, displayName = cleanName)
        }

        val updatedUtterances = utterances.map { u ->
            if (u.speakerId == speakerId) {
                u.copy(speakerName = cleanName)
            } else {
                u
            }
        }

        val formatted = if (updatedUtterances.isNotEmpty()) {
            formatTranscript(updatedUtterances, updatedSpeakers)
        } else {
            ""
        }

        return RenamedDiarizationResult(
            utterances = updatedUtterances,
            speakers = updatedSpeakers,
            formattedTranscript = formatted,
        )
    }
}
