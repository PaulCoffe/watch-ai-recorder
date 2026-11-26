package dev.watchairecorder.mobile.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Transaction
import kotlinx.coroutines.flow.Flow

@Dao
interface RecordingDao {

    @Transaction
    @Query("SELECT * FROM sessions ORDER BY startedAtMs DESC")
    fun observeAllSessionsWithTasks(): Flow<List<SessionWithTasks>>

    @Transaction
    @Query(
        """
        SELECT * FROM sessions
        WHERE title LIKE '%' || :query || '%'
           OR summary LIKE '%' || :query || '%'
           OR transcript LIKE '%' || :query || '%'
           OR tagsJson LIKE '%' || :query || '%'
        ORDER BY startedAtMs DESC
        """,
    )
    fun searchSessionsWithTasks(query: String): Flow<List<SessionWithTasks>>

    @Transaction
    @Query("SELECT * FROM sessions WHERE sessionId = :sessionId LIMIT 1")
    fun observeSessionWithTasks(sessionId: String): Flow<SessionWithTasks?>

    @Query("SELECT * FROM sessions WHERE sessionId = :sessionId LIMIT 1")
    suspend fun getSession(sessionId: String): SessionEntity?

    @Query("SELECT * FROM sessions WHERE syncStatus IN ('pending_upload', 'failed') ORDER BY startedAtMs ASC")
    suspend fun getPendingUploadSessions(): List<SessionEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertSession(session: SessionEntity)

    @Query("DELETE FROM tasks WHERE sessionId = :sessionId")
    suspend fun deleteTasksForSession(sessionId: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertTasks(tasks: List<TaskEntity>)

    @Transaction
    suspend fun replaceTasksForSession(sessionId: String, tasks: List<TaskEntity>) {
        deleteTasksForSession(sessionId)
        if (tasks.isNotEmpty()) {
            insertTasks(tasks)
        }
    }

    @Query("UPDATE tasks SET done = :done WHERE id = :taskId")
    suspend fun updateTaskDone(taskId: Long, done: Boolean)

    @Query("DELETE FROM sessions WHERE sessionId = :sessionId")
    suspend fun deleteSession(sessionId: String)
}
