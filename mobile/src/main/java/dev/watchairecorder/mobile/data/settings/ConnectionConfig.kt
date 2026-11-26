package dev.watchairecorder.mobile.data.settings

enum class ConnectionMode(val label: String) {
    SELF_HOSTED("Self-Hosted Server"),
    BYOK_OPENAI("BYOK (OpenAI / Compatible)"),
    WEBHOOK("Universal Webhook"),
}

enum class ByokProvider(
    val label: String,
    val defaultBaseUrl: String,
    val defaultSttModel: String,
    val defaultLlmModel: String,
) {
    OPENAI(
        label = "OpenAI",
        defaultBaseUrl = "https://api.openai.com/v1",
        defaultSttModel = "whisper-1",
        defaultLlmModel = "gpt-4o-mini",
    ),
    GROQ(
        label = "Groq",
        defaultBaseUrl = "https://api.groq.com/openai/v1",
        defaultSttModel = "whisper-large-v3-turbo",
        defaultLlmModel = "llama-3.3-70b-versatile",
    ),
    GEMINI(
        label = "Google Gemini",
        defaultBaseUrl = "https://generativelanguage.googleapis.com/v1beta",
        defaultSttModel = "gemini-2.5-flash",
        defaultLlmModel = "gemini-2.5-flash",
    ),
    OPENAI_COMPATIBLE(
        label = "OpenAI-Compatible",
        defaultBaseUrl = "https://api.openai.com/v1",
        defaultSttModel = "whisper-1",
        defaultLlmModel = "gpt-4o-mini",
    ),
}

enum class RecordingMode(val label: String, val wireValue: String) {
    AUTO("Auto (Smart Pocket Check)", "auto"),
    WATCH_ONLY("Watch Only", "watch_only"),
    ALWAYS_DUET("Always Duet", "always_duet");

    companion object {
        fun fromWireValue(value: String?): RecordingMode =
            entries.firstOrNull { it.wireValue == value } ?: AUTO
    }
}

data class ConnectionSettings(
    val connectionMode: ConnectionMode = ConnectionMode.SELF_HOSTED,
    val recordingMode: RecordingMode = RecordingMode.AUTO,
    val serverUrl: String = "",
    val bearerToken: String = "",
    val byokProvider: ByokProvider = ByokProvider.OPENAI,
    val byokApiKey: String = "",
    val byokBaseUrl: String = ByokProvider.OPENAI.defaultBaseUrl,
    val byokSttModel: String = ByokProvider.OPENAI.defaultSttModel,
    val byokLlmModel: String = ByokProvider.OPENAI.defaultLlmModel,
    val customSummaryPrompt: String = DEFAULT_SUMMARY_PROMPT,
    val webhookUrl: String = "",
    val webhookHeaderName: String = "",
    val webhookHeaderValue: String = "",
    val webhookIncludeTranscript: Boolean = false,
) {
    fun normalizedServerUrl(): String = serverUrl.trim().trimEnd('/')

    fun normalizedByokBaseUrl(): String = byokBaseUrl.trim().trimEnd('/')

    fun isConfigured(): Boolean = when (connectionMode) {
        ConnectionMode.SELF_HOSTED -> isValidHttpUrl(normalizedServerUrl())
        ConnectionMode.BYOK_OPENAI -> byokApiKey.isNotBlank() && isValidHttpUrl(normalizedByokBaseUrl())
        ConnectionMode.WEBHOOK -> isValidHttpUrl(webhookUrl.trim())
    }

    companion object {
        const val DEFAULT_SUMMARY_PROMPT =
            "Analyze the voice recording transcript. Return strict JSON with keys: " +
                "title (string), category (note|idea|meeting|noise|other), " +
                "summary (string), key_decisions (array of strings), " +
                "action_items (array of objects {\"text\": string, \"done\": false}), " +
                "tags (array of lowercase strings)."

        fun isValidHttpUrl(raw: String): Boolean {
            val trimmed = raw.trim()
            return (trimmed.startsWith("https://") || trimmed.startsWith("http://")) &&
                trimmed.length > 8 &&
                !trimmed.contains(" ")
        }
    }
}
