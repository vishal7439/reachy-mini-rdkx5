package com.irisrobonium.reachyx5

import android.content.Context

/**
 * Everything the user can change in the Settings dialog.
 * Stored only in this app's private storage on the phone (never in the source code or the APK).
 *
 * 0.3: the phone always uses the RDK X5 brain (the old direct Gemini mode is gone), and the app
 * finds the robot and connects to it by itself.
 */
data class AppSettings(
    /** The RDK X5's IP address. Filled in automatically when the app finds the robot. */
    val robotHost: String = "",
    val brainPort: Int = DEFAULT_BRAIN_PORT,
    /** Must match PHONE_TOKEN in the X5's brain.env (empty if that is empty). */
    val brainToken: String = "",
    val muteWhileSpeaking: Boolean = false,
    val greetOnStart: Boolean = true,
    /** 0.3: start talking as soon as the robot is found, like IrisArm connects by itself. */
    val autoTalk: Boolean = true,
    /** 0.3: look for the robot on this Wi-Fi when it does not answer at its saved address. */
    val autoFind: Boolean = true,
) {
    fun save(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("robotHost", robotHost.trim())
            .putInt("brainPort", brainPort)
            .putString("brainToken", brainToken.trim())
            .putBoolean("muteWhileSpeaking", muteWhileSpeaking)
            .putBoolean("greetOnStart", greetOnStart)
            .putBoolean("autoTalk", autoTalk)
            .putBoolean("autoFind", autoFind)
            .apply()
    }

    companion object {
        const val DEFAULT_BRAIN_PORT = 8765
        private const val PREFS = "reachy_x5_settings"

        /** Settings of the old direct Gemini mode (0.1 and 0.2). Removed from the phone on load. */
        private val OLD_KEYS = listOf(
            "apiKey", "tokenUrl", "model", "voice", "silenceMs", "robotPort", "bridgePort", "useX5Brain",
        )

        fun load(context: Context): AppSettings {
            val p = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            if (OLD_KEYS.any { p.contains(it) }) {
                // The Gemini key no longer has any use on this phone: delete it.
                val editor = p.edit()
                OLD_KEYS.forEach { editor.remove(it) }
                editor.apply()
            }
            return AppSettings(
                robotHost = p.getString("robotHost", "") ?: "",
                brainPort = p.getInt("brainPort", DEFAULT_BRAIN_PORT),
                brainToken = p.getString("brainToken", "") ?: "",
                muteWhileSpeaking = p.getBoolean("muteWhileSpeaking", false),
                greetOnStart = p.getBoolean("greetOnStart", true),
                autoTalk = p.getBoolean("autoTalk", true),
                autoFind = p.getBoolean("autoFind", true),
            )
        }
    }
}
