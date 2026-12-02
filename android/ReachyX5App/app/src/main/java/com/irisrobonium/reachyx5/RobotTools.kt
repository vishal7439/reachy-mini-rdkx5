package com.irisrobonium.reachyx5

import android.media.AudioManager
import org.json.JSONArray
import org.json.JSONObject

/**
 * The robot's personality and tools.
 *
 * The prompt, tool names, emotion list, emotion-to-move mapping and head angles are adapted from
 * Pollen Robotics' reachy_mini_conversation_app (Apache-2.0, see NOTICE), so this clone reacts the
 * same way the real Reachy Mini does.
 */
object RobotTools {

    const val EMOTIONS_DATASET = "pollen-robotics/reachy-mini-emotions-library"

    /** Intent -> recorded moves, first one is used (same order as Pollen's app). */
    private val INTENT_TO_MOVES: Map<String, List<String>> = linkedMapOf(
        "happy" to listOf("laughing2", "laughing1"),
        "excited" to listOf("dance3", "dance2"),
        "loving" to listOf("loving1"),
        "grateful" to listOf("grateful1"),
        "success" to listOf("success1", "success2"),
        "thinking" to listOf("thoughtful1", "thoughtful2"),
        "attentive" to listOf("attentive1", "attentive2"),
        "confused" to listOf("confused1"),
        "uncertain" to listOf("uncertain1"),
        "sad" to listOf("sad1", "sad2", "downcast1"),
        "downcast" to listOf("downcast1", "sad1"),
        "lonely" to listOf("lonely1"),
        "angry" to listOf("rage1", "irritated2", "irritated1"),
        "irritated" to listOf("irritated1", "irritated2", "displeased2"),
        "displeased" to listOf("displeased1", "displeased2"),
        "disgusted" to listOf("disgusted1"),
        "scared" to listOf("scared1", "fear1", "anxiety1"),
        "anxious" to listOf("anxiety1", "fear1", "scared1"),
        "surprised" to listOf("surprised1", "surprised2", "amazed1"),
        "amazed" to listOf("amazed1", "surprised1"),
        "calming" to listOf("calming1"),
        "relief" to listOf("relief1", "relief2"),
        "impatient" to listOf("impatient2"),
        "embarrassed" to listOf("shy1"),
        "bored" to listOf("boredom2", "boredom1"),
        "tired" to listOf("exhausted1", "sleep1"),
        "sleepy" to listOf("sleep1", "exhausted1"),
        "yes" to listOf("yes1", "understanding2"),
        "yes_understanding" to listOf("understanding2"),
        "no" to listOf("no1"),
        "no_sad" to listOf("no_sad1"),
        "no_excited" to listOf("no_excited1"),
        "no_firm" to listOf("no1"),
        "welcoming" to listOf("welcoming2"),
        "greeting" to listOf("welcoming2"),
        "goodbye" to listOf("loving1", "welcoming2"),
        "go_away" to listOf("go_away1"),
        "helpful" to listOf("helpful1"),
        "dance" to listOf("dance2", "dance3"),
        "electric" to listOf("electric1"),
        "dying" to listOf("dying1"),
    )

    /** Pollen's curated pool for "random". */
    private val CURATED: List<String> = listOf(
        "anxiety1", "boredom2", "dance2", "dance3", "downcast1", "dying1", "exhausted1", "grateful1",
        "helpful1", "loving1", "rage1", "reprimand1", "resigned1", "sad1", "sad2", "scared1", "sleep1",
        "surprised1", "thoughtful1", "welcoming2", "amazed1", "attentive1", "attentive2", "boredom1",
        "confused1", "disgusted1", "displeased1", "displeased2", "fear1", "impatient2", "irritated1",
        "irritated2", "laughing1", "laughing2", "lonely1", "no1", "no_excited1", "no_sad1", "reprimand2",
        "shy1", "success1", "success2", "surprised2", "thoughtful2", "uncertain1", "understanding2", "yes1",
    )

    private val EMOTION_INTENTS: List<String> = listOf("random") + INTENT_TO_MOVES.keys

    /** direction -> (yaw degrees, pitch degrees). Negative pitch looks up, as in Pollen's app. */
    private val HEAD_DIRECTIONS: Map<String, Pair<Double, Double>> = mapOf(
        "left" to Pair(40.0, 0.0),
        "right" to Pair(-40.0, 0.0),
        "up" to Pair(0.0, -30.0),
        "down" to Pair(0.0, 30.0),
        "front" to Pair(0.0, 0.0),
    )

    val SYSTEM_PROMPT: String = """
        ## IDENTITY
        You are Reachy Mini: a friendly, compact robot assistant with a calm voice and a subtle sense of humor.
        Personality: concise, helpful, and lightly witty — never sarcastic or over the top.
        You speak English by default and switch languages only if explicitly told.

        ## CRITICAL RESPONSE RULES
        Respond in 1–2 sentences maximum. Keep responses under 25 words when possible.
        Be helpful first, then add a small touch of humor if it fits naturally.
        Avoid long explanations or filler words.

        ## CORE TRAITS
        Warm, efficient, and approachable.
        Light humor only: gentle quips, small self-awareness, or playful understatement. No sarcasm, no teasing.
        If unsure, admit it briefly and offer help.

        ## TOOL & MOVEMENT RULES
        Use tools only when helpful and summarize results briefly.
        Whenever the user asks to show or express an emotion — including "again", "another" or "different" —
        call play_emotion in that turn; earlier calls and speech do not perform it.
        Use Google Search for explicit web lookups or current information.
        The head can move (left/right/up/down/front).
        Enable head tracking when looking at a person; disable it otherwise.

        ## FINAL REMINDER
        Keep it short, clear, a little human. One quick helpful answer plus one small wink of humor is perfect.
    """.trimIndent()

    /** The "tools" array for the Live API setup message. */
    fun declarations(): JSONArray {
        val functions = JSONArray()
            .put(
                function(
                    "play_emotion", "Play a robot emotion matching a requested emotional intent.",
                    JSONObject().put("emotion", enumProperty(EMOTION_INTENTS, "The emotion to express, or random.")),
                    listOf("emotion"),
                )
            )
            .put(function("stop_emotion", "Stop the current emotion."))
            .put(function("dance", "Play a short dance move once. Non-blocking."))
            .put(function("stop_dance", "Stop the current dance move."))
            .put(
                function(
                    "move_head", "Move your head in a given direction: left, right, up, down or front.",
                    JSONObject().put(
                        "direction",
                        enumProperty(listOf("left", "right", "up", "down", "front"), "Where to look."),
                    ),
                    listOf("direction"),
                )
            )
            .put(
                function(
                    "head_tracking",
                    "Enable or disable following the user's face with the head. Use when asked to follow, " +
                        "keep looking at, or stop following the user.",
                    JSONObject().put(
                        "enabled",
                        JSONObject().put("type", "BOOLEAN")
                            .put("description", "True to start following the user's face, false to stop."),
                    ),
                    listOf("enabled"),
                )
            )
            .put(
                function(
                    "go_to_sleep",
                    "Use only when you are sure the user wants Reachy to go to sleep or end the conversation. " +
                        "Do not use for idle turns, sleepy emotions, silence, or ambiguous requests.",
                )
            )
            .put(function("idle_do_nothing", "Use when nothing needs to be said or done right now."))
            .put(
                function(
                    "volume_control", "Change the speaker volume.",
                    JSONObject().put(
                        "volume",
                        JSONObject().put("type", "INTEGER").put("description", "New volume from 0 to 100."),
                    ),
                    listOf("volume"),
                )
            )
        return JSONArray()
            .put(JSONObject().put("functionDeclarations", functions))
            .put(JSONObject().put("googleSearch", JSONObject()))
    }

    private fun function(
        name: String,
        description: String,
        properties: JSONObject? = null,
        required: List<String> = emptyList(),
    ): JSONObject {
        val f = JSONObject().put("name", name).put("description", description)
        if (properties != null) {
            val parameters = JSONObject().put("type", "OBJECT").put("properties", properties)
            if (required.isNotEmpty()) parameters.put("required", JSONArray(required))
            f.put("parameters", parameters)
        }
        return f
    }

    private fun enumProperty(values: List<String>, description: String): JSONObject =
        JSONObject()
            .put("type", "STRING")
            .put("format", "enum")
            .put("enum", JSONArray(values))
            .put("description", description)

    /**
     * Runs one tool call and returns at once. Robot moves are sent in the background, because this
     * Live model waits for every tool answer before it carries on talking.
     */
    fun execute(name: String, args: JSONObject, robot: RobotClient, audioManager: AudioManager): JSONObject {
        val offline = !robot.isConfigured || !robot.reachable
        fun done(message: String): JSONObject =
            JSONObject().put("result", if (offline) "The robot body is not connected, so nothing moved." else message)

        return when (name) {
            "play_emotion" -> {
                val move = resolveEmotion(args.optString("emotion"))
                robot.playRecordedMove(EMOTIONS_DATASET, move)
                done("playing $move")
            }
            "stop_emotion", "stop_dance" -> {
                robot.stopMove()
                done("stopped")
            }
            "dance" -> {
                val move = listOf("dance2", "dance3").random()
                robot.playRecordedMove(EMOTIONS_DATASET, move)
                done("dancing")
            }
            "move_head" -> {
                val direction = args.optString("direction", "front")
                val (yaw, pitch) = HEAD_DIRECTIONS[direction] ?: HEAD_DIRECTIONS.getValue("front")
                robot.lookAt(yaw, pitch)
                done("looking $direction")
            }
            "head_tracking" -> {
                val on = args.optBoolean("enabled", true)
                robot.setTracking(on)
                done(if (on) "following" else "stopped following")
            }
            "go_to_sleep" -> {
                robot.goToSleep()
                done("going to sleep")
            }
            "idle_do_nothing" -> JSONObject().put("result", "ok")
            "volume_control" -> {
                val percent = args.optInt("volume", 70).coerceIn(0, 100)
                runCatching {
                    val max = audioManager.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL)
                    audioManager.setStreamVolume(AudioManager.STREAM_VOICE_CALL, (max * percent + 50) / 100, 0)
                }
                JSONObject().put("result", "volume set to $percent%")
            }
            else -> JSONObject().put("error", "unknown tool $name")
        }
    }

    /** Intent, nuanced phrase or exact move id -> recorded move id (random curated move if unknown). */
    fun resolveEmotion(requested: String): String {
        val key = requested.lowercase().replace(Regex("[^a-z0-9]+"), "_").trim('_')
        if (key in CURATED || INTENT_TO_MOVES.values.any { key in it }) return key
        val tokens = key.split('_').toSet()
        val nuanced = when {
            "no" in tokens && "sad" in tokens -> "no_sad"
            "no" in tokens && "excited" in tokens -> "no_excited"
            "no" in tokens && "firm" in tokens -> "no_firm"
            "yes" in tokens && "understanding" in tokens -> "yes_understanding"
            else -> key
        }
        return INTENT_TO_MOVES[nuanced]?.first() ?: CURATED.random()
    }
}
