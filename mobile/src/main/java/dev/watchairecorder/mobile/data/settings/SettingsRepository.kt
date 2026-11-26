package dev.watchairecorder.mobile.data.settings

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.dataStore: DataStore<Preferences> by preferencesDataStore(name = "watch_ai_settings")

class SettingsRepository(private val context: Context) {

    private object Keys {
        val CONNECTION_MODE = stringPreferencesKey("connection_mode")
        val RECORDING_MODE = stringPreferencesKey("recording_mode")
        val SERVER_URL = stringPreferencesKey("server_url")
        val BEARER_TOKEN = stringPreferencesKey("bearer_token")
        val BYOK_PROVIDER = stringPreferencesKey("byok_provider")
        val BYOK_API_KEY = stringPreferencesKey("byok_api_key")
        val BYOK_BASE_URL = stringPreferencesKey("byok_base_url")
        val BYOK_STT_MODEL = stringPreferencesKey("byok_stt_model")
        val BYOK_LLM_MODEL = stringPreferencesKey("byok_llm_model")
        val CUSTOM_SUMMARY_PROMPT = stringPreferencesKey("custom_summary_prompt")
        val WEBHOOK_URL = stringPreferencesKey("webhook_url")
        val WEBHOOK_HEADER_NAME = stringPreferencesKey("webhook_header_name")
        val WEBHOOK_HEADER_VALUE = stringPreferencesKey("webhook_header_value")
        val WEBHOOK_INCLUDE_TRANSCRIPT = booleanPreferencesKey("webhook_include_transcript")
    }

    val settings: Flow<ConnectionSettings> = context.dataStore.data.map(::fromPreferences)

    suspend fun update(transform: (ConnectionSettings) -> ConnectionSettings) {
        context.dataStore.edit { prefs ->
            val updated = transform(fromPreferences(prefs))
            prefs[Keys.CONNECTION_MODE] = updated.connectionMode.name
            prefs[Keys.RECORDING_MODE] = updated.recordingMode.name
            prefs[Keys.SERVER_URL] = updated.serverUrl.trim()
            prefs[Keys.BEARER_TOKEN] = updated.bearerToken.trim()
            prefs[Keys.BYOK_PROVIDER] = updated.byokProvider.name
            prefs[Keys.BYOK_API_KEY] = updated.byokApiKey.trim()
            prefs[Keys.BYOK_BASE_URL] = updated.byokBaseUrl.trim()
            prefs[Keys.BYOK_STT_MODEL] = updated.byokSttModel.trim()
            prefs[Keys.BYOK_LLM_MODEL] = updated.byokLlmModel.trim()
            prefs[Keys.CUSTOM_SUMMARY_PROMPT] = updated.customSummaryPrompt.trim()
            prefs[Keys.WEBHOOK_URL] = updated.webhookUrl.trim()
            prefs[Keys.WEBHOOK_HEADER_NAME] = updated.webhookHeaderName.trim()
            prefs[Keys.WEBHOOK_HEADER_VALUE] = updated.webhookHeaderValue.trim()
            prefs[Keys.WEBHOOK_INCLUDE_TRANSCRIPT] = updated.webhookIncludeTranscript
        }
    }

    private fun fromPreferences(prefs: Preferences): ConnectionSettings {
        val provider = prefs[Keys.BYOK_PROVIDER]?.let { name ->
            runCatching { ByokProvider.valueOf(name) }.getOrNull()
        } ?: ByokProvider.OPENAI

        return ConnectionSettings(
            connectionMode = prefs[Keys.CONNECTION_MODE]?.let { name ->
                runCatching { ConnectionMode.valueOf(name) }.getOrNull()
            } ?: ConnectionMode.SELF_HOSTED,
            recordingMode = prefs[Keys.RECORDING_MODE]?.let { name ->
                runCatching { RecordingMode.valueOf(name) }.getOrNull()
            } ?: RecordingMode.AUTO,
            serverUrl = prefs[Keys.SERVER_URL].orEmpty(),
            bearerToken = prefs[Keys.BEARER_TOKEN].orEmpty(),
            byokProvider = provider,
            byokApiKey = prefs[Keys.BYOK_API_KEY].orEmpty(),
            byokBaseUrl = prefs[Keys.BYOK_BASE_URL] ?: provider.defaultBaseUrl,
            byokSttModel = prefs[Keys.BYOK_STT_MODEL] ?: provider.defaultSttModel,
            byokLlmModel = prefs[Keys.BYOK_LLM_MODEL] ?: provider.defaultLlmModel,
            customSummaryPrompt = prefs[Keys.CUSTOM_SUMMARY_PROMPT]
                ?.takeIf { it.isNotBlank() }
                ?: ConnectionSettings.DEFAULT_SUMMARY_PROMPT,
            webhookUrl = prefs[Keys.WEBHOOK_URL].orEmpty(),
            webhookHeaderName = prefs[Keys.WEBHOOK_HEADER_NAME].orEmpty(),
            webhookHeaderValue = prefs[Keys.WEBHOOK_HEADER_VALUE].orEmpty(),
            webhookIncludeTranscript = prefs[Keys.WEBHOOK_INCLUDE_TRANSCRIPT] ?: false,
        )
    }
}
