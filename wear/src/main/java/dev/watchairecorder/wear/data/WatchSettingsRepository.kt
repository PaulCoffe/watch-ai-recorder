package dev.watchairecorder.wear.data

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.watchSettingsDataStore by preferencesDataStore(name = "watch_settings")

data class WatchSettings(
    val serverUrl: String = "",
    val apiToken: String = "",
    val standaloneFallbackEnabled: Boolean = false,
)

class WatchSettingsRepository(private val context: Context) {

    private object Keys {
        val SERVER_URL = stringPreferencesKey("server_url")
        val API_TOKEN = stringPreferencesKey("api_token")
        val STANDALONE_FALLBACK_ENABLED = booleanPreferencesKey("standalone_fallback_enabled")
    }

    val settingsFlow: Flow<WatchSettings> = context.watchSettingsDataStore.data.map { prefs ->
        WatchSettings(
            serverUrl = prefs[Keys.SERVER_URL].orEmpty(),
            apiToken = prefs[Keys.API_TOKEN].orEmpty(),
            standaloneFallbackEnabled = prefs[Keys.STANDALONE_FALLBACK_ENABLED] ?: false,
        )
    }

    suspend fun getSettings(): WatchSettings = settingsFlow.first()

    suspend fun updateSettings(
        serverUrl: String,
        apiToken: String,
        standaloneFallbackEnabled: Boolean,
    ) {
        context.watchSettingsDataStore.edit { prefs ->
            prefs[Keys.SERVER_URL] = serverUrl.trim()
            prefs[Keys.API_TOKEN] = apiToken.trim()
            prefs[Keys.STANDALONE_FALLBACK_ENABLED] = standaloneFallbackEnabled
        }
    }
}
