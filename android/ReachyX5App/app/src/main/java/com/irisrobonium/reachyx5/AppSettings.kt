package com.irisrobonium.reachyx5

import android.content.Context

/**
 * Everything the user can change in the Settings dialog.
 * Stored only in this app's private storage on the phone (never in the source code or the APK).
 */
data class AppSettings(
    val apiKey: String = "",
    val tokenUrl: String = "",
    val model: String = DEFAULT_MODEL,
    val voice: String = DEFAULT_VOICE,
    val robotHost: String = "",
    val robotPort: Int = 8000,
    val bridgePort: Int = 8766,
    val silenceMs: Int = 500,
    val muteWhileSpeaking: Boolean = false,
    val greetOnStart: Boolean = true,
    /** On: the RDK X5 runs the brain (Gemini online, local models offline); the phone is its mic and speaker. */
    val useX5Brain: Boolean = true,
    val brainPort: Int = 8765,
    /** Must match PHONE_TOKEN in the X5's brain.env (empty if that is empty). */
    val brainToken: String = "",
) {
    fun save(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("apiKey", apiKey.trim())
            .putString("tokenUrl", tokenUrl.trim())
            .putString("model", model.trim().ifEmpty { DEFAULT_MODEL })
            .putString("voice", voice.trim().ifEmpty { DEFAULT_VOICE })
            .putString("robotHost", robotHost.trim())
            .putInt("robotPort", robotPort)
            .putInt("bridgePort", bridgePort)
            .putInt("silenceMs", silenceMs)
            .putBoolean("muteWhileSpeaking", muteWhileSpeaking)
            .putBoolean("greetOnStart", greetOnStart)
            .putBoolean("useX5Brain", useX5Brain)
            .putInt("brainPort", brainPort)
            .putString("brainToken", brainToken.trim())
            .apply()
    }

    companion object {
        /** Free on the Gemini API free tier. Change to "gemini-3.8-live" in Settings to use the newer model. */
        const val DEFAULT_MODEL = "gemini-3.1-flash-live-preview"
        const val DEFAULT_VOICE = "Puck"
        private const val PREFS = "reachy_x5_settings"

        fun load(context: Context): AppSettings {
            val p = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            return AppSettings(
                apiKey = p.getString("apiKey", "") ?: "",
                tokenUrl = p.getString("tokenUrl", "") ?: "",
                model = p.getString("model", DEFAULT_MODEL) ?: DEFAULT_MODEL,
                voice = p.getString("voice", DEFAULT_VOICE) ?: DEFAULT_VOICE,
                robotHost = p.getString("robotHost", "") ?: "",
                robotPort = p.getInt("robotPort", 8000),
                bridgePort = p.getInt("bridgePort", 8766),
                silenceMs = p.getInt("silenceMs", 500),
                muteWhileSpeaking = p.getBoolean("muteWhileSpeaking", false),
                greetOnStart = p.getBoolean("greetOnStart", true),
                useX5Brain = p.getBoolean("useX5Brain", true),
                brainPort = p.getInt("brainPort", 8765),
                brainToken = p.getString("brainToken", "") ?: "",
            )
        }
    }
}
