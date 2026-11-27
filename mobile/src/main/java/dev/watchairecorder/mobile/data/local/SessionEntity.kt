package dev.watchairecorder.mobile.data.local

import androidx.room.Embedded
import androidx.room.Entity
import androidx.room.ForeignKey
import androidx.room.Index
import androidx.room.PrimaryKey
import androidx.room.Relation

@Entity(tableName = "sessions")
data class SessionEntity(
    @PrimaryKey val sessionId: String,
    val startedAtMs: Long,
    val stoppedAtMs: Long? = null,
    val durationSec: Double = 0.0,
    val sourceType: String = "watch_only",
    val status: String = "recording",
    val syncStatus: String = "local",
    val watchAudioPath: String? = null,
    val phoneAudioPath: String? = null,
    val mixAudioPath: String? = null,
    val selectedTrack: String = "watch",
    val title: String? = null,
    val category: String? = null,
    val summary: String? = null,
    val keyDecisionsJson: String = "[]",
    val tagsJson: String = "[]",
    val utterancesJson: String = "[]",
    val speakersJson: String = "[]",
    val speakersCount: Int = 0,
    val transcript: String? = null,
    val language: String? = null,
    val inPocket: Boolean = false,
    val isFlatFaceDown: Boolean = false,
    val lux: Float? = null,
    val proximityCm: Float? = null,
    val accelZ: Float? = null,
    val recordingMode: String = "auto",
    val syncOffsetMs: Double? = null,
    val watchSnrDb: Double? = null,
    val phoneSnrDb: Double? = null,
    val phoneDiscardedReason: String? = null,
    val remoteAudioMixUrl: String? = null,
    val remoteAudioWatchUrl: String? = null,
    val remoteAudioPhoneUrl: String? = null,
    val keepAudio: Boolean = false,
    val errorMessage: String? = null,
    val createdAtMs: Long = System.currentTimeMillis(),
    val updatedAtMs: Long = System.currentTimeMillis(),
)

@Entity(
    tableName = "tasks",
    foreignKeys = [
        ForeignKey(
            entity = SessionEntity::class,
            parentColumns = ["sessionId"],
            childColumns = ["sessionId"],
            onDelete = ForeignKey.CASCADE,
        ),
    ],
    indices = [Index(value = ["sessionId"])],
)
data class TaskEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val sessionId: String,
    val taskIndex: Int,
    val text: String,
    val done: Boolean = false,
)

data class SessionWithTasks(
    @Embedded val session: SessionEntity,
    @Relation(
        parentColumn = "sessionId",
        entityColumn = "sessionId",
    )
    val tasks: List<TaskEntity>,
)
