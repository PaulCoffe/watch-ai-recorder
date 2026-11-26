package dev.watchairecorder.mobile.sensors

import dev.watchairecorder.mobile.data.settings.RecordingMode
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SensorPocketDetectorTest {

    @Test
    fun `flat face-down on table is not in pocket and records in auto mode`() {
        val snapshot = SensorSnapshot(
            lux = 0.0f,
            proximityCm = 0.0f,
            proximityMaxRangeCm = 5.0f,
            accelX = 0.1f,
            accelY = -0.2f,
            accelZ = -9.78f,
            gyroMagnitude = 0.01f,
        )

        val result = SensorPocketDetector.evaluate(snapshot)

        assertTrue(result.isDark)
        assertTrue(result.isCovered)
        assertTrue(result.isFlatFaceDown)
        assertFalse(result.inPocket)
        assertTrue(result.shouldRecordPhone(RecordingMode.AUTO))
    }

    @Test
    fun `dark covered and tilted in pocket detects pocket and skips auto phone mic`() {
        val snapshot = SensorSnapshot(
            lux = 1.5f,
            proximityCm = 0.0f,
            proximityMaxRangeCm = 5.0f,
            accelX = 1.2f,
            accelY = -9.4f,
            accelZ = 1.8f,
            gyroMagnitude = 1.25f,
        )

        val result = SensorPocketDetector.evaluate(snapshot)

        assertTrue(result.isDark)
        assertTrue(result.isCovered)
        assertFalse(result.isFlatFaceDown)
        assertTrue(result.inPocket)
        assertFalse(result.shouldRecordPhone(RecordingMode.AUTO))
    }

    @Test
    fun `always duet overrides pocket detection`() {
        val snapshot = SensorSnapshot(
            lux = 0.0f,
            proximityCm = 0.0f,
            proximityMaxRangeCm = 5.0f,
            accelX = 0.5f,
            accelY = 9.3f,
            accelZ = 1.0f,
        )

        val result = SensorPocketDetector.evaluate(snapshot)

        assertTrue(result.inPocket)
        assertTrue(result.shouldRecordPhone(RecordingMode.ALWAYS_DUET))
        assertFalse(result.shouldRecordPhone(RecordingMode.WATCH_ONLY))
    }

    @Test
    fun `dark room on desk stand without proximity cover is not in pocket`() {
        val snapshot = SensorSnapshot(
            lux = 2.0f,
            proximityCm = 5.0f,
            proximityMaxRangeCm = 5.0f,
            accelX = 0.0f,
            accelY = 7.2f,
            accelZ = 6.5f,
        )

        val result = SensorPocketDetector.evaluate(snapshot)

        assertTrue(result.isDark)
        assertFalse(result.isCovered)
        assertFalse(result.inPocket)
        assertTrue(result.shouldRecordPhone(RecordingMode.AUTO))
    }

    @Test
    fun `bright covered sensor is not in pocket`() {
        val snapshot = SensorSnapshot(
            lux = 250.0f,
            proximityCm = 0.0f,
            proximityMaxRangeCm = 5.0f,
            accelX = 0.2f,
            accelY = 9.1f,
            accelZ = 2.0f,
        )

        val result = SensorPocketDetector.evaluate(snapshot)

        assertFalse(result.isDark)
        assertTrue(result.isCovered)
        assertFalse(result.inPocket)
    }

    @Test
    fun `missing sensor readings safely default to not in pocket`() {
        val snapshot = SensorSnapshot(
            lux = null,
            proximityCm = null,
            accelX = null,
            accelY = null,
            accelZ = null,
        )

        val result = SensorPocketDetector.evaluate(snapshot)

        assertFalse(result.isFlatFaceDown)
        assertFalse(result.inPocket)
        assertTrue(result.shouldRecordPhone(RecordingMode.AUTO))
    }
}
