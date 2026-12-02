package com.irisrobonium.reachyx5

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicInteger

/**
 * Link to the brain service on the RDK X5 (reachy_x5_brain, see its PROTOCOL.md).
 *
 * In this mode the phone is only the robot's microphone and speaker: it streams 16 kHz mic audio to
 * the X5 and plays the 24 kHz voice the X5 sends back. Gemini (online) or the local models
 * (offline) run on the X5, and the Gemini key stays there.
 */
class X5BrainClient(private val http: OkHttpClient, private val listener: Listener) {

    interface Listener {
        fun onBrainOpen()
        fun onBrainAudio(pcm24k: ByteArray)
        fun onBrainEvent(event: JSONObject)

        /** canRetry is false when trying again cannot help (wrong token, another phone took over). */
        fun onBrainClosed(reason: String, canRetry: Boolean)
    }

    @Volatile private var socket: WebSocket? = null

    /** Bumped on every connect and close, so callbacks from an old socket are ignored. */
    private val generation = AtomicInteger()

    @Volatile var isOpen: Boolean = false
        private set

    fun connect(host: String, port: Int, token: String, greet: Boolean) {
        close()
        val myGeneration = generation.get()
        val builder = Request.Builder().url("ws://${host.trim()}:$port/phone")
        if (token.isNotBlank()) builder.header("Authorization", "Bearer ${token.trim()}")
        socket = http.newWebSocket(builder.build(), object : WebSocketListener() {
            private fun isCurrent() = generation.get() == myGeneration

            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (!isCurrent()) return
                isOpen = true
                val hello = JSONObject()
                    .put("t", "hello")
                    .put("app", "reachy-x5-android")
                    .put("greet", greet)
                    .put("in_rate", 16000)
                    .put("out_rate", 24000)
                webSocket.send(hello.toString())
                listener.onBrainOpen()
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (!isCurrent()) return
                val event = runCatching { JSONObject(text) }.getOrNull() ?: return
                listener.onBrainEvent(event)
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                if (isCurrent()) listener.onBrainAudio(bytes.toByteArray())
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (!isCurrent()) return
                socket = null
                isOpen = false
                val text = if (code == REPLACED) {
                    "Another phone connected to the RDK X5 brain"
                } else if (reason.isBlank()) {
                    "The RDK X5 closed the link ($code)"
                } else {
                    "$reason ($code)"
                }
                listener.onBrainClosed(text, canRetry = code != REPLACED)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (!isCurrent()) return
                socket = null
                isOpen = false
                val status = response?.code
                val text = when (status) {
                    401 -> "The RDK X5 refused the brain token. Check \"Brain token\" in Settings."
                    null -> "Cannot reach the RDK X5 brain at $host:$port (${t.message ?: t.javaClass.simpleName})"
                    else -> "The RDK X5 brain answered HTTP $status"
                }
                listener.onBrainClosed(text, canRetry = status != 401)
            }
        })
    }

    /** Closes the link on purpose. No onBrainClosed callback is sent for this. */
    fun close() {
        generation.incrementAndGet()
        val s = socket
        socket = null
        isOpen = false
        s?.close(1000, "bye")
    }

    fun sendAudio(pcm16k: ByteArray, length: Int) {
        val s = socket ?: return
        if (!isOpen) return
        s.send(pcm16k.toByteString(0, length))
    }

    fun sendEvent(event: JSONObject) {
        val s = socket ?: return
        if (isOpen) s.send(event.toString())
    }

    companion object {
        /** Close code the brain uses when a newer phone connection replaces this one. */
        private const val REPLACED = 4000
    }
}
