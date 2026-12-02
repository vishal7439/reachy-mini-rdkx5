package com.irisrobonium.reachyx5

import android.util.Base64
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.atomic.AtomicInteger

/**
 * One Gemini Live session over a raw WebSocket (no SDK needed), following https://ai.google.dev/api/live.
 *
 * The phone talks to Gemini directly (no extra hop through the robot), which is the fastest path.
 * Audio in: 16 kHz 16-bit mono PCM. Audio out: 24 kHz 16-bit mono PCM.
 */
class GeminiLiveClient(private val http: OkHttpClient, private val listener: Listener) {

    interface Listener {
        fun onLiveReady()
        fun onLiveAudio(pcm24k: ByteArray)
        fun onLiveInterrupted()
        fun onLiveTurnComplete()
        fun onLiveInputText(text: String)
        fun onLiveOutputText(text: String)
        fun onLiveToolCall(id: String, name: String, args: JSONObject)
        fun onLiveGoAway()
        /** canRetry is false when trying again cannot help (bad key, unknown model, refused request). */
        fun onLiveClosed(reason: String, canRetry: Boolean)
    }

    data class Config(
        val model: String,
        val voice: String,
        val systemPrompt: String,
        val tools: JSONArray,
        val silenceMs: Int,
        val apiKey: String,
        /** Short-lived token from your own server (the RDK X5). When set, the API key is not used. */
        val ephemeralToken: String?,
    )

    @Volatile private var socket: WebSocket? = null

    /** Bumped on every connect and close, so callbacks from an old socket are ignored. */
    private val generation = AtomicInteger()

    @Volatile var isReady: Boolean = false
        private set

    /** Latest session-resumption handle. Reconnecting with it keeps the conversation going. */
    @Volatile var resumeHandle: String? = null

    fun connect(config: Config) {
        close()
        val myGeneration = generation.get()
        val url = if (config.ephemeralToken != null) {
            "$BASE.BidiGenerateContentConstrained?access_token=" + URLEncoder.encode(config.ephemeralToken, "UTF-8")
        } else {
            "$BASE.BidiGenerateContent?key=" + URLEncoder.encode(config.apiKey, "UTF-8")
        }
        val request = Request.Builder().url(url).build()
        socket = http.newWebSocket(request, object : WebSocketListener() {
            private fun isCurrent() = generation.get() == myGeneration

            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(setupMessage(config).toString())
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (isCurrent()) handle(text)
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                if (isCurrent()) handle(bytes.utf8())
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (isCurrent()) {
                    socket = null
                    isReady = false
                    listener.onLiveClosed(
                        if (reason.isBlank()) "closed ($code)" else "$reason ($code)",
                        canRetry = code !in PERMANENT_CLOSE_CODES,
                    )
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (isCurrent()) {
                    socket = null
                    isReady = false
                    val httpInfo = response?.let { " (HTTP ${it.code})" } ?: ""
                    val status = response?.code
                    listener.onLiveClosed(
                        (t.message ?: t.javaClass.simpleName) + httpInfo,
                        canRetry = status == null || status == 429 || status >= 500,
                    )
                }
            }
        })
    }

    /** Closes the session on purpose. No onLiveClosed callback is sent for this. */
    fun close() {
        generation.incrementAndGet()
        val s = socket
        socket = null
        isReady = false
        s?.close(1000, "bye")
    }

    fun sendAudio(pcm16k: ByteArray, length: Int) {
        val s = socket ?: return
        if (!isReady) return
        val b64 = Base64.encodeToString(pcm16k, 0, length, Base64.NO_WRAP)
        s.send("{\"realtimeInput\":{\"audio\":{\"data\":\"$b64\",\"mimeType\":\"audio/pcm;rate=16000\"}}}")
    }

    /** Text "spoken" to the model during the session (this model takes text through realtimeInput). */
    fun sendText(text: String) {
        val s = socket ?: return
        s.send(JSONObject().put("realtimeInput", JSONObject().put("text", text)).toString())
    }

    fun sendToolResponse(id: String, name: String, response: JSONObject) {
        val s = socket ?: return
        val functionResponse = JSONObject().put("id", id).put("name", name).put("response", response)
        val message = JSONObject().put(
            "toolResponse",
            JSONObject().put("functionResponses", JSONArray().put(functionResponse)),
        )
        s.send(message.toString())
    }

    private fun setupMessage(c: Config): JSONObject {
        val generationConfig = JSONObject()
            .put("responseModalities", JSONArray().put("AUDIO"))
            .put(
                "speechConfig",
                JSONObject().put(
                    "voiceConfig",
                    JSONObject().put("prebuiltVoiceConfig", JSONObject().put("voiceName", c.voice)),
                ),
            )
        val activityDetection = JSONObject()
            .put("disabled", false)
            .put("endOfSpeechSensitivity", "END_SENSITIVITY_HIGH")
            .put("silenceDurationMs", c.silenceMs)
        val setup = JSONObject()
            .put("model", if (c.model.startsWith("models/")) c.model else "models/${c.model}")
            .put("generationConfig", generationConfig)
            .put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", c.systemPrompt))))
            .put("tools", c.tools)
            .put(
                "realtimeInputConfig",
                JSONObject()
                    .put("automaticActivityDetection", activityDetection)
                    .put("activityHandling", "START_OF_ACTIVITY_INTERRUPTS"),
            )
            .put("inputAudioTranscription", JSONObject())
            .put("outputAudioTranscription", JSONObject())
            .put("contextWindowCompression", JSONObject().put("slidingWindow", JSONObject()))
            .put("sessionResumption", resumeHandle?.let { JSONObject().put("handle", it) } ?: JSONObject())
        return JSONObject().put("setup", setup)
    }

    private fun handle(text: String) {
        val msg = try {
            JSONObject(text)
        } catch (e: JSONException) {
            return
        }

        if (msg.has("setupComplete")) {
            isReady = true
            listener.onLiveReady()
        }

        msg.optJSONObject("serverContent")?.let { content ->
            content.optJSONObject("modelTurn")?.optJSONArray("parts")?.let { parts ->
                for (i in 0 until parts.length()) {
                    val inline = parts.optJSONObject(i)?.optJSONObject("inlineData") ?: continue
                    if (inline.optString("mimeType").startsWith("audio/pcm")) {
                        val data = inline.optString("data")
                        if (data.isNotEmpty()) listener.onLiveAudio(Base64.decode(data, Base64.DEFAULT))
                    }
                }
            }
            content.optJSONObject("inputTranscription")?.optString("text")
                ?.takeIf { it.isNotEmpty() }?.let { listener.onLiveInputText(it) }
            content.optJSONObject("outputTranscription")?.optString("text")
                ?.takeIf { it.isNotEmpty() }?.let { listener.onLiveOutputText(it) }
            if (content.optBoolean("interrupted")) listener.onLiveInterrupted()
            if (content.optBoolean("turnComplete")) listener.onLiveTurnComplete()
        }

        msg.optJSONObject("toolCall")?.optJSONArray("functionCalls")?.let { calls ->
            for (i in 0 until calls.length()) {
                val call = calls.optJSONObject(i) ?: continue
                listener.onLiveToolCall(
                    call.optString("id"),
                    call.optString("name"),
                    call.optJSONObject("args") ?: JSONObject(),
                )
            }
        }

        msg.optJSONObject("sessionResumptionUpdate")?.let { update ->
            val handle = update.optString("newHandle")
            if (update.optBoolean("resumable") && handle.isNotEmpty()) resumeHandle = handle
        }

        if (msg.has("goAway")) listener.onLiveGoAway()
    }

    companion object {
        /** 1007: invalid argument (for example a bad API key). 1008: policy (for example an unknown model). */
        private val PERMANENT_CLOSE_CODES = setOf(1007, 1008)

        private const val BASE =
            "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService"
    }
}
