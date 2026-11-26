package dev.watchairecorder.mobile

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import dev.watchairecorder.mobile.data.local.AppDatabase
import dev.watchairecorder.mobile.data.settings.SettingsRepository
import dev.watchairecorder.mobile.network.ByokClient
import dev.watchairecorder.mobile.network.SelfHostedClient
import dev.watchairecorder.mobile.network.WebhookClient
import dev.watchairecorder.mobile.recording.PhoneRecorderService
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import java.util.concurrent.TimeUnit

class WatchAiApp : Application() {

    lateinit var database: AppDatabase
        private set
    lateinit var settingsRepository: SettingsRepository
        private set
    lateinit var okHttpClient: OkHttpClient
        private set
    lateinit var selfHostedClient: SelfHostedClient
        private set
    lateinit var byokClient: ByokClient
        private set
    lateinit var webhookClient: WebhookClient
        private set

    override fun onCreate() {
        super.onCreate()
        database = AppDatabase.create(this)
        settingsRepository = SettingsRepository(this)

        val logging = HttpLoggingInterceptor().apply {
            level = HttpLoggingInterceptor.Level.BASIC
            redactHeader("Authorization")
            redactHeader("x-goog-api-key")
        }

        okHttpClient = OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .readTimeout(120, TimeUnit.SECONDS)
            .writeTimeout(120, TimeUnit.SECONDS)
            .addInterceptor(logging)
            .build()

        selfHostedClient = SelfHostedClient(okHttpClient)
        byokClient = ByokClient(okHttpClient)
        webhookClient = WebhookClient(okHttpClient)

        createNotificationChannels()
    }

    private fun createNotificationChannels() {
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            PhoneRecorderService.CHANNEL_ID,
            getString(R.string.recording_notification_channel_name),
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = getString(R.string.recording_notification_channel_desc)
            setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }
}
