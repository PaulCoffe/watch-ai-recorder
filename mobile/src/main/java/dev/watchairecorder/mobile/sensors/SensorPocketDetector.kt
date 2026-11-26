package dev.watchairecorder.mobile.sensors

import dev.watchairecorder.mobile.data.settings.RecordingMode
import kotlin.math.abs
import kotlin.math.min

data class SensorSnapshot(
    val lux: Float?,
    val proximityCm: Float?,
    val proximityMaxRangeCm: Float = 5.0f,
    val accelX: Float?,
    val accelY: Float?,
    val accelZ: Float?,
    val gyroMagnitude: Float? = null,
)

data class PocketEvaluation(
    val isDark: Boolean,
    val isCovered: Boolean,
    val isFlatFaceDown: Boolean,
    val inPocket: Boolean,
    val snapshot: SensorSnapshot,
) {
    fun shouldRecordPhone(mode: RecordingMode): Boolean = when (mode) {
        RecordingMode.WATCH_ONLY -> false
        RecordingMode.ALWAYS_DUET -> true
        RecordingMode.AUTO -> !inPocket
    }
}

/**
 * Evaluates 3-sensor telemetry (Light + Proximity + Accelerometer/Gyroscope) per docs/CONTRACTS.md:
 * - Phone lying flat face-down on a table has accel_z <= -8.5 (|accel_z| > 8.5) with low X/Y tilt.
 *   Even though its screen is dark and covered by the table, edge microphones remain unobstructed,
 *   so in_pocket MUST be false and duet recording proceeds.
 * - Phone is considered in_pocket only when dark, proximity is near, AND it is NOT flat face-down.
 */
object SensorPocketDetector {
    const val DARK_LUX_THRESHOLD = 10.0f
    const val PROXIMITY_NEAR_MAX_CM = 3.0f
    const val FACE_DOWN_ACCEL_Z_THRESHOLD = -8.5f
    const val FLAT_TILT_MAX_XY = 2.5f

    fun evaluate(snapshot: SensorSnapshot): PocketEvaluation {
        val isFlatFaceDown = snapshot.accelZ != null &&
            snapshot.accelX != null &&
            snapshot.accelY != null &&
            snapshot.accelZ <= FACE_DOWN_ACCEL_Z_THRESHOLD &&
            abs(snapshot.accelX) < FLAT_TILT_MAX_XY &&
            abs(snapshot.accelY) < FLAT_TILT_MAX_XY

        val isDark = snapshot.lux != null && snapshot.lux < DARK_LUX_THRESHOLD

        val nearThreshold = min(PROXIMITY_NEAR_MAX_CM, snapshot.proximityMaxRangeCm.coerceAtLeast(0.5f))
        val isCovered = snapshot.proximityCm != null && snapshot.proximityCm < nearThreshold

        val inPocket = isDark && isCovered && !isFlatFaceDown

        return PocketEvaluation(
            isDark = isDark,
            isCovered = isCovered,
            isFlatFaceDown = isFlatFaceDown,
            inPocket = inPocket,
            snapshot = snapshot,
        )
    }
}
