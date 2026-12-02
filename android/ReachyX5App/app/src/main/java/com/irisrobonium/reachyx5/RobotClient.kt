package com.irisrobonium.reachyx5

import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.util.concurrent.Executors

/**
 * Talks to the robot (the RDK X5 in the head).
 *
 *  - HTTP to Pollen's Reachy Mini daemon (default port 8000): moves, recorded emotions,
 *    wake up / sleep and face tracking. These are the daemon's own REST endpoints.
 *  - UDP "events" (default port 8766) for a small bridge on the X5: speech loudness for
 *    head sway, and who is talking. See PROTOCOL.md. Nothing breaks if nobody listens.
 */
class RobotClient(private val http: OkHttpClient) {

    @Volatile private var host: String = ""
    @Volatile private var port: Int = 8000
    @Volatile private var bridgePort: Int = 8766
    @Volatile private var lastMoveUuid: String? = null
    @Volatile private var bridgeAddress: InetAddress? = null

    private val udpExecutor = Executors.newSingleThreadExecutor()
    private var udpSocket: DatagramSocket? = null // only used on udpExecutor

    val isConfigured: Boolean
        get() = host.isNotBlank()

    /** Result of the latest status check (the app checks every few seconds). */
    @Volatile var reachable: Boolean = false

    fun configure(host: String, port: Int, bridgePort: Int) {
        val newHost = host.trim()
        if (newHost != this.host || port != this.port) reachable = false
        this.host = newHost
        this.port = port
        this.bridgePort = bridgePort
        bridgeAddress = null
    }

    private fun url(path: String) = "http://$host:$port$path"

    // ------------------------------------------------------------------ daemon REST API

    /** Blocking. Call from a background thread. */
    fun isOnline(): Boolean {
        if (!isConfigured) return false
        return try {
            val request = Request.Builder().url(url("/api/daemon/status")).get().build()
            http.newCall(request).execute().use { it.isSuccessful }
        } catch (e: Exception) {
            false
        }
    }

    fun wakeUp() = post("/api/move/play/wake_up", null)

    fun goToSleep() = post("/api/move/play/goto_sleep", null)

    fun setTracking(enabled: Boolean) =
        post(if (enabled) "/api/media/tracking/enable" else "/api/media/tracking/disable", null)

    /** Same target Pollen's move_head tool uses: head turned, antennas and body back to 0. Degrees in. */
    fun lookAt(yawDeg: Double, pitchDeg: Double, durationS: Double = 1.0) {
        val pose = JSONObject()
            .put("x", 0.0).put("y", 0.0).put("z", 0.0)
            .put("roll", 0.0)
            .put("pitch", Math.toRadians(pitchDeg))
            .put("yaw", Math.toRadians(yawDeg))
        val body = JSONObject()
            .put("head_pose", pose)
            .put("antennas", JSONArray().put(0.0).put(0.0))
            .put("body_yaw", 0.0)
            .put("duration", durationS)
            .put("interpolation", "minjerk")
        post("/api/move/goto", body.toString(), rememberUuid = true)
    }

    /** Plays one of Pollen's recorded moves, e.g. dataset "pollen-robotics/reachy-mini-emotions-library", move "yes1". */
    fun playRecordedMove(dataset: String, move: String) =
        post("/api/move/play/recorded-move-dataset/$dataset/$move", null, rememberUuid = true)

    fun stopMove() {
        val uuid = lastMoveUuid ?: return
        post("/api/move/stop", JSONObject().put("uuid", uuid).toString())
    }

    private fun post(path: String, json: String?, rememberUuid: Boolean = false) {
        if (!isConfigured) return
        val body = (json ?: "").toRequestBody(if (json != null) JSON_TYPE else null)
        val request = Request.Builder().url(url(path)).post(body).build()
        http.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                // Robot offline: the robot status line in the app already shows it.
            }

            override fun onResponse(call: Call, response: Response) {
                response.use {
                    if (rememberUuid && it.isSuccessful) {
                        val text = it.body?.string().orEmpty()
                        runCatching { JSONObject(text).optString("uuid") }.getOrNull()
                            ?.takeIf { uuid -> uuid.isNotEmpty() }
                            ?.let { uuid -> lastMoveUuid = uuid }
                    }
                }
            }
        })
    }

    // ------------------------------------------------------------------ UDP events for the X5 bridge

    fun sendEvent(event: JSONObject) {
        if (!isConfigured) return
        val payload = event.toString().toByteArray(Charsets.UTF_8)
        udpExecutor.execute {
            try {
                val address = bridgeAddress ?: InetAddress.getByName(host).also { bridgeAddress = it }
                val socket = udpSocket ?: DatagramSocket().also { udpSocket = it }
                socket.send(DatagramPacket(payload, payload.size, address, bridgePort))
            } catch (e: Exception) {
                // Nobody listening yet, or Wi-Fi hiccup: events are best effort.
            }
        }
    }

    fun close() {
        udpExecutor.execute {
            udpSocket?.close()
            udpSocket = null
        }
        udpExecutor.shutdown()
    }

    companion object {
        private val JSON_TYPE = "application/json".toMediaType()
    }
}
