package dev.watchairecorder.mobile.ui.screens

import android.media.AudioAttributes
import android.media.MediaPlayer
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.watchairecorder.mobile.data.local.SessionEntity
import dev.watchairecorder.mobile.data.settings.ConnectionMode
import dev.watchairecorder.mobile.data.settings.ConnectionSettings
import dev.watchairecorder.mobile.ui.MainViewModel
import kotlinx.coroutines.delay
import java.io.File

private enum class AudioTrackOption(val key: String, val label: String) {
    MIX("mix", "Final Mix"),
    WATCH("watch", "Watch"),
    PHONE("phone", "Phone"),
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun SessionDetailScreen(
    sessionId: String,
    viewModel: MainViewModel,
    onBack: () -> Unit,
) {
    val sessionWithTasks by viewModel.observeSession(sessionId).collectAsStateWithLifecycle(initialValue = null)
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    var showDeleteDialog by remember { mutableStateOf(false) }

    LaunchedEffect(sessionId, sessionWithTasks?.session?.status) {
        val status = sessionWithTasks?.session?.status
        if (status == "queued" || status == "processing") {
            delay(3_000)
            viewModel.refreshSession(sessionId)
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        text = sessionWithTasks?.session?.title?.takeIf { it.isNotBlank() }
                            ?: "Session Details",
                        maxLines = 1,
                    )
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                    }
                },
                actions = {
                    IconButton(onClick = { viewModel.reprocessSession(sessionId) }) {
                        Icon(Icons.Default.Refresh, contentDescription = "Reprocess")
                    }
                    IconButton(onClick = { showDeleteDialog = true }) {
                        Icon(Icons.Default.Delete, contentDescription = "Delete")
                    }
                },
            )
        },
    ) { innerPadding ->
        val data = sessionWithTasks
        if (data == null) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding),
                contentAlignment = Alignment.Center,
            ) {
                CircularProgressIndicator()
            }
            return@Scaffold
        }

        val session = data.session
        val decisions = MainViewModel.decodeStringList(session.keyDecisionsJson)
        val tags = MainViewModel.decodeStringList(session.tagsJson)

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "${sourceLabel(session.sourceType)} • ${formatTime(session.startedAtMs)} • ${formatDuration(session.durationSec)}",
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.primary,
                )
                Spacer(modifier = Modifier.weight(1f))
                Text(
                    text = statusLabel(session.status, session.syncStatus),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            if (session.syncStatus == "failed" || !session.errorMessage.isNullOrBlank()) {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                    ),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = session.errorMessage ?: "Upload failed",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(onClick = { viewModel.retryUpload(session.sessionId) }) {
                            Text("Retry")
                        }
                    }
                }
            }

            AudioPlayerCard(session = session, settings = settings)

            if (!session.summary.isNullOrBlank()) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text(
                            text = "AI Summary",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        Text(
                            text = session.summary,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                }
            }

            if (decisions.isNotEmpty()) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text(
                            text = "Key Decisions",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        decisions.forEach { decision ->
                            Text(
                                text = "• $decision",
                                style = MaterialTheme.typography.bodyMedium,
                                modifier = Modifier.padding(vertical = 2.dp),
                            )
                        }
                    }
                }
            }

            if (data.tasks.isNotEmpty()) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text(
                            text = "Action Items",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        data.tasks.sortedBy { it.taskIndex }.forEach { task ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { viewModel.toggleTaskDone(session.sessionId, task) }
                                    .padding(vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Checkbox(
                                    checked = task.done,
                                    onCheckedChange = {
                                        viewModel.toggleTaskDone(session.sessionId, task)
                                    },
                                )
                                Spacer(modifier = Modifier.width(6.dp))
                                Text(
                                    text = task.text,
                                    style = MaterialTheme.typography.bodyMedium,
                                    textDecoration = if (task.done) TextDecoration.LineThrough else null,
                                    color = if (task.done) {
                                        MaterialTheme.colorScheme.onSurfaceVariant
                                    } else {
                                        MaterialTheme.colorScheme.onSurface
                                    },
                                )
                            }
                        }
                    }
                }
            }

            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = "Full Transcript",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = session.transcript?.takeIf { it.isNotBlank() }
                            ?: if (session.status == "queued" || session.status == "processing") {
                                "Transcription in progress..."
                            } else {
                                "No transcript available yet."
                            },
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = "Sensor & Audio Telemetry",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = buildString {
                            append("Mode: ${session.recordingMode} • In pocket: ${session.inPocket} • Face-down: ${session.isFlatFaceDown}")
                            session.syncOffsetMs?.let { append("\nSync offset: ${"%.1f".format(it)} ms") }
                            session.watchSnrDb?.let { append(" • Watch SNR: ${"%.1f".format(it)} dB") }
                            session.phoneSnrDb?.let { append(" • Phone SNR: ${"%.1f".format(it)} dB") }
                            session.phoneDiscardedReason?.let { append("\nPhone track note: $it") }
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (tags.isNotEmpty()) {
                        Spacer(modifier = Modifier.height(8.dp))
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            tags.forEach { tag ->
                                AssistChip(onClick = {}, label = { Text("#$tag") })
                            }
                        }
                    }
                }
            }
        }
    }

    if (showDeleteDialog) {
        AlertDialog(
            onDismissRequest = { showDeleteDialog = false },
            title = { Text("Delete Session?") },
            text = { Text("Removes this session and any local cached audio from the phone.") },
            confirmButton = {
                Button(
                    onClick = {
                        showDeleteDialog = false
                        viewModel.deleteSession(sessionId, onDeleted = onBack)
                    },
                ) {
                    Text("Delete")
                }
            },
            dismissButton = {
                TextButton(onClick = { showDeleteDialog = false }) {
                    Text("Cancel")
                }
            },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AudioPlayerCard(
    session: SessionEntity,
    settings: ConnectionSettings,
) {
    val context = LocalContext.current

    fun resolveTrackSource(track: AudioTrackOption): String? {
        val localPath = when (track) {
            AudioTrackOption.MIX -> session.mixAudioPath
            AudioTrackOption.WATCH -> session.watchAudioPath
            AudioTrackOption.PHONE -> session.phoneAudioPath
        }
        if (!localPath.isNullOrBlank() && File(localPath).exists()) {
            return localPath
        }
        if (settings.connectionMode == ConnectionMode.SELF_HOSTED && settings.isConfigured()) {
            val relUrl = when (track) {
                AudioTrackOption.MIX -> session.remoteAudioMixUrl
                AudioTrackOption.WATCH -> session.remoteAudioWatchUrl
                AudioTrackOption.PHONE -> session.remoteAudioPhoneUrl
            }
            if (!relUrl.isNullOrBlank()) {
                return "${settings.normalizedServerUrl()}$relUrl"
            }
        }
        return null
    }

    val initialTrack = remember(session.sessionId, session.selectedTrack) {
        AudioTrackOption.entries.firstOrNull {
            it.key == session.selectedTrack && resolveTrackSource(it) != null
        } ?: AudioTrackOption.entries.firstOrNull { resolveTrackSource(it) != null }
            ?: AudioTrackOption.WATCH
    }

    var selectedTrack by remember(session.sessionId) { mutableStateOf(initialTrack) }
    var isPlaying by remember { mutableStateOf(false) }
    var isPreparing by remember { mutableStateOf(false) }
    var playerError by remember { mutableStateOf<String?>(null) }
    var durationMs by remember { mutableIntStateOf(0) }
    var positionMs by remember { mutableIntStateOf(0) }
    var sliderFraction by remember { mutableFloatStateOf(0f) }

    val activeSource = resolveTrackSource(selectedTrack)
    val mediaPlayer = remember(activeSource) {
        MediaPlayer().apply {
            setAudioAttributes(
                AudioAttributes.Builder()
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .build(),
            )
        }
    }

    DisposableEffect(activeSource) {
        isPlaying = false
        isPreparing = false
        playerError = null
        durationMs = 0
        positionMs = 0
        sliderFraction = 0f

        if (activeSource != null) {
            isPreparing = true
            runCatching {
                if (activeSource.startsWith("http://") || activeSource.startsWith("https://")) {
                    val headers = if (settings.bearerToken.isNotBlank()) {
                        mapOf("Authorization" to "Bearer ${settings.bearerToken.trim()}")
                    } else {
                        emptyMap()
                    }
                    mediaPlayer.setDataSource(context, Uri.parse(activeSource), headers)
                } else {
                    mediaPlayer.setDataSource(activeSource)
                }
                mediaPlayer.setOnPreparedListener { mp ->
                    isPreparing = false
                    durationMs = mp.duration.coerceAtLeast(0)
                }
                mediaPlayer.setOnCompletionListener {
                    isPlaying = false
                    positionMs = 0
                    sliderFraction = 0f
                }
                mediaPlayer.setOnErrorListener { _, what, extra ->
                    isPreparing = false
                    isPlaying = false
                    playerError = "Audio unavailable (code $what/$extra)"
                    true
                }
                mediaPlayer.prepareAsync()
            }.onFailure { err ->
                isPreparing = false
                playerError = err.message ?: "Failed to load audio"
            }
        }

        onDispose {
            runCatching {
                if (mediaPlayer.isPlaying) mediaPlayer.stop()
                mediaPlayer.release()
            }
        }
    }

    LaunchedEffect(isPlaying, activeSource) {
        while (isPlaying) {
            runCatching {
                if (mediaPlayer.isPlaying) {
                    val pos = mediaPlayer.currentPosition
                    val dur = mediaPlayer.duration.coerceAtLeast(1)
                    positionMs = pos
                    durationMs = dur
                    sliderFraction = (pos.toFloat() / dur.toFloat()).coerceIn(0f, 1f)
                }
            }
            delay(250L)
        }
    }

    Card(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Audio Playback",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold,
            )
            Spacer(modifier = Modifier.height(8.dp))

            SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                AudioTrackOption.entries.forEachIndexed { index, option ->
                    val available = resolveTrackSource(option) != null
                    SegmentedButton(
                        selected = selectedTrack == option,
                        onClick = { selectedTrack = option },
                        enabled = available,
                        shape = SegmentedButtonDefaults.itemShape(
                            index = index,
                            count = AudioTrackOption.entries.size,
                        ),
                    ) {
                        Text(option.label, maxLines = 1)
                    }
                }
            }

            Spacer(modifier = Modifier.height(10.dp))

            if (activeSource == null) {
                Text(
                    text = "Track not available locally or on server yet.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            } else if (playerError != null) {
                Text(
                    text = playerError.orEmpty(),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            } else {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    FilledIconButton(
                        enabled = !isPreparing,
                        onClick = {
                            runCatching {
                                if (mediaPlayer.isPlaying) {
                                    mediaPlayer.pause()
                                    isPlaying = false
                                } else {
                                    mediaPlayer.start()
                                    isPlaying = true
                                }
                            }
                        },
                    ) {
                        Icon(
                            imageVector = if (isPlaying) Icons.Default.Pause else Icons.Default.PlayArrow,
                            contentDescription = if (isPlaying) "Pause" else "Play",
                        )
                    }

                    Spacer(modifier = Modifier.width(8.dp))

                    Column(modifier = Modifier.weight(1f)) {
                        Slider(
                            value = sliderFraction,
                            enabled = durationMs > 0,
                            onValueChange = { frac ->
                                sliderFraction = frac
                                if (durationMs > 0) {
                                    val targetMs = (frac * durationMs).toInt()
                                    positionMs = targetMs
                                    runCatching { mediaPlayer.seekTo(targetMs) }
                                }
                            },
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = formatDuration(positionMs / 1000.0),
                                style = MaterialTheme.typography.labelSmall,
                            )
                            Text(
                                text = formatDuration(durationMs / 1000.0),
                                style = MaterialTheme.typography.labelSmall,
                            )
                        }
                    }
                }
            }
        }
    }
}
