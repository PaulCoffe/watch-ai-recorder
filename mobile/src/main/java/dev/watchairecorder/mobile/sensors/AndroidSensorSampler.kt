package dev.watchairecorder.mobile.sensors

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.math.sqrt

class AndroidSensorSampler(context: Context) {
    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager

    suspend fun sample(timeoutMs: Long = 400L): SensorSnapshot {
        val lightSensor = sensorManager.getDefaultSensor(Sensor.TYPE_LIGHT)
        val proximitySensor = sensorManager.getDefaultSensor(Sensor.TYPE_PROXIMITY)
        val accelSensor = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
        val gyroSensor = sensorManager.getDefaultSensor(Sensor.TYPE_GYROSCOPE)

        var lux: Float? = null
        var proximityCm: Float? = null
        val maxRange = proximitySensor?.maximumRange ?: 5.0f
        var accelX: Float? = null
        var accelY: Float? = null
        var accelZ: Float? = null
        var gyroMagnitude: Float? = null

        val gotRequired = CompletableDeferred<Unit>()
        fun checkReady() {
            val hasLight = lightSensor == null || lux != null
            val hasProx = proximitySensor == null || proximityCm != null
            val hasAccel = accelSensor == null || accelZ != null
            if (hasLight && hasProx && hasAccel && !gotRequired.isCompleted) {
                gotRequired.complete(Unit)
            }
        }

        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent) {
                when (event.sensor.type) {
                    Sensor.TYPE_LIGHT -> lux = event.values.firstOrNull()
                    Sensor.TYPE_PROXIMITY -> proximityCm = event.values.firstOrNull()
                    Sensor.TYPE_ACCELEROMETER -> {
                        if (event.values.size >= 3) {
                            accelX = event.values[0]
                            accelY = event.values[1]
                            accelZ = event.values[2]
                        }
                    }
                    Sensor.TYPE_GYROSCOPE -> {
                        if (event.values.size >= 3) {
                            val gx = event.values[0]
                            val gy = event.values[1]
                            val gz = event.values[2]
                            gyroMagnitude = sqrt(gx * gx + gy * gy + gz * gz)
                        }
                    }
                }
                checkReady()
            }

            override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
        }

        val registered = mutableListOf<Sensor>()
        listOfNotNull(lightSensor, proximitySensor, accelSensor, gyroSensor).forEach { sensor ->
            if (sensorManager.registerListener(listener, sensor, SensorManager.SENSOR_DELAY_FASTEST)) {
                registered.add(sensor)
            }
        }

        try {
            checkReady()
            withTimeoutOrNull(timeoutMs) {
                gotRequired.await()
            }
        } finally {
            if (registered.isNotEmpty()) {
                sensorManager.unregisterListener(listener)
            }
        }

        return SensorSnapshot(
            lux = lux,
            proximityCm = proximityCm,
            proximityMaxRangeCm = maxRange,
            accelX = accelX,
            accelY = accelY,
            accelZ = accelZ,
            gyroMagnitude = gyroMagnitude,
        )
    }
}
