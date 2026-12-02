package com.irisrobonium.reachyx5

import android.app.Application
import android.content.Context
import android.media.AudioManager
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** One line of the on-screen conversation. who is "You", "Robot" or "Tool". */
data class Line(val who: String, val text: String, val open: Boolean = false)

data class UiState(
    val settings: AppSettings = AppSettings(),
    val running: Boolean = false,
    val gemini: String = "Not connected",
    val robot: String = "Checking the robot…",
    val userSpeaking: Boolean = false,
    val botSpeaking: Boolean = false,
    /** null until the mic has been opened once. */
    val echoCanceller: Boolean? = null,
    val lastReplyMs: Long? = null,
    val avgReplyMs: Long? = null,
    val lines: List<Line> = emptyList(),
    val notice: String? = null,
    val error: String? = null,
    // Added in 0.2, from the RDK X5 brain 0.2: the mode switch, the wake word and the Controls tab.
    /** auto, online or offline; null until the X5 has told us. */
    val brainMode: String? = null,
    /** The emergency stop is on: the servos are limp until Wake up. */
    val estop: Boolean = false,
    /** The wake phrase ("Hey Reachy"), or empty when the X5 has no wake word. */
    val wakeWord: String = "",
    /** With the wake word: true while the robot listens, false while it waits for its name. */
    val awake: Boolean = true,
    /** Every recorded move the X5 can play. */
    val moves: List<String> = emptyList(),
    val movesLoading: Boolean = false,
    /** What the last control button did, shown in the Controls tab. */
    val controlStatus: String = "",
)

/**
 * Runs one conversation. Two ways, chosen in Settings:
 *  - RDK X5 brain (default): phone mic -> RDK X5 (Gemini online, local models offline) -> phone speaker.
 *    The X5 also moves the robot.
 *  - Direct: phone mic -> Gemini Live -> phone speaker, with Gemini's tool calls sent to the robot.
 * In both, speech events go to the robot for head sway and listening poses.
 */
class ConversationViewModel(app: Application) : AndroidViewModel(app),
    GeminiLiveClient.Listener, AudioEngine.Events, X5BrainClient.Listener {

    /** Short timeouts for the robot's REST API and the token URL. */
    private val http = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(6, TimeUnit.SECONDS)
        .writeTimeout(6, TimeUnit.SECONDS)
        .build()

    /** Same connection pool, no read timeout and a keep-alive ping, for the long Gemini WebSocket. */
    private val wsHttp = http.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    private val audioManager = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val robot = RobotClient(http)
    private val live = GeminiLiveClient(wsHttp, this)
    private val x5 = X5BrainClient(wsHttp, this)

    private val _ui = MutableStateFlow(UiState(settings = AppSettings.load(app)))
    val ui: StateFlow<UiState> = _ui.asStateFlow()

    // Changed on the main thread only.
    @Volatile private var audio: AudioEngine? = null
    private var connectJob: Job? = null
    private var reconnectAttempts = 0
    private var greetPending = false
    private var readyAt = 0L

    // Touched from the network and audio threads.
    @Volatile private var goAwayPending = false
    @Volatile private var modelTurnActive = false
    @Volatile private var userSpeakingNow = false
    @Volatile private var lastUserVoiceAt = 0L
    /** True while a conversation runs through the RDK X5 brain. */
    @Volatile private var useX5 = false
    private val replyTimes = ArrayList<Long>() // guarded by itself

    init {
        applyRobotSettings(_ui.value.settings)
        viewModelScope.launch(Dispatchers.IO) {
            while (isActive) {
                refreshRobotStatus()
                delay(5_000)
            }
        }
    }

    // ------------------------------------------------------------------ buttons

    fun start() {
        if (_ui.value.running) return
        val s = _ui.value.settings
        if (s.useX5Brain) {
            if (s.robotHost.isBlank()) {
                _ui.update { it.copy(error = "Open Settings and enter the RDK X5's IP address first.", notice = null) }
                return
            }
        } else if (s.apiKey.isBlank() && s.tokenUrl.isBlank()) {
            _ui.update { it.copy(error = "Open Settings and paste your Gemini API key first.", notice = null) }
            return
        }
        val engine = AudioEngine(getApplication(), this)
        engine.muteMicWhileBotSpeaks = s.muteWhileSpeaking
        try {
            engine.start()
        } catch (e: Exception) {
            _ui.update { it.copy(error = e.message ?: "The microphone or speaker could not be opened.", notice = null) }
            return
        }
        audio = engine
        reconnectAttempts = 0
        readyAt = 0L
        greetPending = s.greetOnStart
        goAwayPending = false
        modelTurnActive = false
        lastUserVoiceAt = 0L
        live.resumeHandle = null
        useX5 = s.useX5Brain
        _ui.update {
            it.copy(
                running = true,
                gemini = if (s.useX5Brain) "Connecting to the RDK X5…" else "Connecting…",
                echoCanceller = engine.echoCancellerActive,
                lines = emptyList(),
                notice = null,
                error = null,
            )
        }
        if (s.useX5Brain) {
            connectX5() // the X5 wakes the robot itself
        } else {
            robot.wakeUp()
            viewModelScope.launch(Dispatchers.IO) { refreshRobotStatus() }
            connectLive()
        }
    }

    fun stop() {
        if (!_ui.value.running) return
        stopInternal()
        _ui.update { it.copy(gemini = "Not connected") }
    }

    /** Checks the daemon, then plays Pollen's "yes1" nod. */
    fun testRobot() {
        val s = _ui.value.settings
        if (s.robotHost.isBlank()) {
            _ui.update { it.copy(error = "Open Settings and enter the robot's IP address first.", notice = null) }
            return
        }
        if (s.useX5Brain) {
            testRobotThroughX5(s)
            return
        }
        _ui.update { it.copy(notice = "Checking the robot…", error = null) }
        viewModelScope.launch {
            val online = withContext(Dispatchers.IO) { robot.isOnline() }
            robot.reachable = online
            if (online) {
                robot.playRecordedMove(RobotTools.EMOTIONS_DATASET, "yes1")
                _ui.update { it.copy(notice = "The robot answered. It should nod now.", robot = robotStatusText(s, true)) }
            } else {
                _ui.update {
                    it.copy(
                        notice = null,
                        robot = robotStatusText(s, false),
                        error = "No answer from http://${s.robotHost}:${s.robotPort}/api/daemon/status. " +
                            "Check that the daemon is running on the RDK X5 and the phone is on the same Wi-Fi.",
                    )
                }
            }
        }
    }

    // ------------------------------------------------------------------ 0.2: mode switch and controls

    /** Auto, Online or Offline: the X5 switches at once (even mid-conversation) and saves the choice. */
    fun setBrainMode(mode: String) {
        val s = controlSettings() ?: return
        _ui.update { it.copy(notice = "Switching the brain to $mode…", error = null) }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/mode?mode=$mode", post = true) }
            _ui.update {
                when {
                    result == null -> it.copy(notice = null, error = noAnswer(s))
                    result.optBoolean("ok") -> {
                        val now = result.optString("brain_mode", mode)
                        it.copy(
                            brainMode = now,
                            error = null,
                            notice = "Brain mode: ${modeName(now)}." +
                                if (result.optBoolean("saved")) " Saved on the RDK X5." else "",
                        )
                    }
                    else -> it.copy(notice = null, error = result.optString("error").ifEmpty { OLD_BRAIN })
                }
            }
        }
    }

    /** One button of the Controls tab. The X5 brain (0.2 or newer) moves the robot. */
    fun action(name: String, args: JSONObject = JSONObject()) {
        val s = controlSettings() ?: return
        val estop = name == "emergency_stop"
        _ui.update { it.copy(controlStatus = if (estop) "Emergency stop…" else "Sending ${name.replace('_', ' ')}…") }
        viewModelScope.launch {
            val body = JSONObject().put("name", name).put("args", args)
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/action", post = true, body = body) }
            _ui.update {
                when {
                    result == null && estop -> it.copy(
                        controlStatus = "",
                        notice = null,
                        error = "EMERGENCY STOP NOT CONFIRMED: no answer from the RDK X5. Unplug the servo power now!",
                    )
                    result == null -> it.copy(controlStatus = "", notice = null, error = noAnswer(s))
                    result.optBoolean("ok") -> it.copy(
                        controlStatus = result.optString("message").ifEmpty { "Done" },
                        estop = when (name) {
                            "emergency_stop" -> true
                            "wake_up", "motors_on" -> false
                            else -> it.estop
                        },
                    )
                    else -> it.copy(
                        controlStatus = "",
                        notice = null,
                        error = result.optString("error").ifEmpty { OLD_BRAIN },
                    )
                }
            }
        }
    }

    /** Asks the X5 for every recorded move it can play, for the Controls tab. */
    fun loadMoves() {
        val s = _ui.value.settings
        if (!s.useX5Brain || s.robotHost.isBlank() || _ui.value.movesLoading) return
        _ui.update { it.copy(movesLoading = true) }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/moves") }
            val array = result?.optJSONArray("moves")
            val moves = if (array == null) {
                emptyList()
            } else {
                List(array.length()) { i -> array.optString(i) }.filter { it.isNotBlank() }
            }
            _ui.update {
                when {
                    moves.isNotEmpty() -> it.copy(moves = moves, movesLoading = false)
                    result == null -> it.copy(movesLoading = false, notice = null, error = noAnswer(s))
                    else -> it.copy(
                        movesLoading = false,
                        notice = null,
                        error = result.optString("error").ifEmpty { OLD_BRAIN },
                    )
                }
            }
        }
    }

    /** The settings, if the control buttons can be used with them; otherwise shows why not. */
    private fun controlSettings(): AppSettings? {
        val s = _ui.value.settings
        val problem = when {
            !s.useX5Brain -> "The control buttons need the RDK X5 brain. Turn on \"Use the RDK X5 as the brain\" in Settings."
            s.robotHost.isBlank() -> "Open Settings and enter the RDK X5's IP address first."
            else -> null
        }
        if (problem != null) {
            _ui.update { it.copy(error = problem, notice = null) }
            return null
        }
        return s
    }

    private fun noAnswer(s: AppSettings) =
        "No answer from the RDK X5 brain at ${s.robotHost}:${s.brainPort}. " +
            "Check that reachy-brain is running and the phone is on the same Wi-Fi."

    private fun modeName(mode: String) = when (mode) {
        "auto" -> "Auto (online when possible)"
        "online" -> "Online (Gemini)"
        "offline" -> "Offline (on the RDK X5)"
        else -> mode
    }

    /** Copies the 0.2 fields of a brain status (pushed or from GET /status) into the screen state. */
    private fun withBrainStatus(state: UiState, status: JSONObject?): UiState {
        if (status == null || !status.has("brain")) return state
        return state.copy(
            brainMode = if (status.has("brain_mode")) status.optString("brain_mode") else state.brainMode,
            estop = status.optBoolean("estop", false),
            wakeWord = status.optString("wake_word", ""),
            awake = status.optBoolean("awake", true),
        )
    }

    fun saveSettings(newSettings: AppSettings) {
        val app = getApplication<Application>()
        val before = _ui.value.settings
        newSettings.save(app)
        val saved = AppSettings.load(app)
        applyRobotSettings(saved)
        audio?.muteMicWhileBotSpeaks = saved.muteWhileSpeaking
        val geminiChanged = saved.apiKey != before.apiKey || saved.tokenUrl != before.tokenUrl ||
            saved.model != before.model || saved.voice != before.voice || saved.silenceMs != before.silenceMs ||
            saved.useX5Brain != before.useX5Brain || saved.brainPort != before.brainPort ||
            saved.brainToken != before.brainToken || (saved.useX5Brain && saved.robotHost != before.robotHost)
        _ui.update {
            it.copy(
                settings = saved,
                error = null,
                notice = if (it.running && geminiChanged) {
                    "Saved. Press Stop, then Start, to use the new settings."
                } else {
                    "Settings saved."
                },
            )
        }
        viewModelScope.launch(Dispatchers.IO) { refreshRobotStatus() }
    }

    fun showError(message: String) {
        _ui.update { it.copy(error = message, notice = null) }
    }

    fun dismissMessages() {
        _ui.update { it.copy(error = null, notice = null) }
    }

    override fun onCleared() {
        stopInternal()
        robot.close()
        http.dispatcher.executorService.shutdown()
        http.connectionPool.evictAll()
        super.onCleared()
    }

    // ------------------------------------------------------------------ Gemini session

    private fun connectLive(delayMs: Long = 0L) {
        connectJob?.cancel()
        connectJob = viewModelScope.launch {
            if (delayMs > 0) delay(delayMs)
            if (!_ui.value.running) return@launch
            val s = _ui.value.settings
            var token: String? = null
            if (s.tokenUrl.isNotBlank()) {
                token = fetchToken(s.tokenUrl)
                if (token == null) {
                    handleClosed("No token from ${s.tokenUrl}", canRetry = true)
                    return@launch
                }
            }
            if (!_ui.value.running) return@launch
            live.connect(
                GeminiLiveClient.Config(
                    model = s.model,
                    voice = s.voice,
                    systemPrompt = RobotTools.SYSTEM_PROMPT,
                    tools = RobotTools.declarations(),
                    silenceMs = s.silenceMs,
                    apiKey = s.apiKey,
                    ephemeralToken = token,
                )
            )
        }
    }

    /** Your own server (for example on the RDK X5) answers {"token": "auth_tokens/..."} or the bare token. */
    private suspend fun fetchToken(url: String): String? = withContext(Dispatchers.IO) {
        try {
            http.newCall(Request.Builder().url(url).get().build()).execute().use { response ->
                if (!response.isSuccessful) return@use null
                val body = response.body?.string().orEmpty().trim()
                val token = if (body.startsWith("{")) {
                    val json = JSONObject(body)
                    json.optString("token").ifEmpty { json.optString("name") }
                } else {
                    body
                }
                token.ifEmpty { null }
            }
        } catch (e: Exception) {
            null
        }
    }

    /** Main thread. */
    private fun handleClosed(reason: String, canRetry: Boolean) {
        if (!_ui.value.running) return
        modelTurnActive = false
        var retry = canRetry
        if (!retry && live.resumeHandle != null) {
            // The old conversation could not be resumed: start a fresh one instead.
            live.resumeHandle = null
            retry = true
        }
        if (readyAt > 0L && SystemClock.elapsedRealtime() - readyAt > 30_000) reconnectAttempts = 0
        readyAt = 0L
        if (!retry || reconnectAttempts >= MAX_RECONNECTS) {
            stopInternal()
            _ui.update { it.copy(gemini = "Not connected", error = "Gemini ended the session: $reason") }
            return
        }
        reconnectAttempts++
        _ui.update { it.copy(gemini = "Reconnecting ($reconnectAttempts of $MAX_RECONNECTS)…") }
        connectLive(if (reconnectAttempts == 1) 200L else 1_000L * reconnectAttempts)
    }

    /** Main thread. Gemini asked us to move to a fresh connection; the conversation carries on. */
    private fun refreshSession() {
        if (!_ui.value.running || !goAwayPending) return
        goAwayPending = false
        _ui.update { it.copy(gemini = "Refreshing the connection…") }
        connectLive()
    }

    private fun stopInternal() {
        connectJob?.cancel()
        connectJob = null
        live.close()
        live.resumeHandle = null
        x5.close()
        useX5 = false
        audio?.stop()
        audio = null
        goAwayPending = false
        modelTurnActive = false
        userSpeakingNow = false
        _ui.update { it.copy(running = false, userSpeaking = false, botSpeaking = false) }
        robot.sendEvent(JSONObject().put("t", "bot").put("speaking", false))
        robot.sendEvent(JSONObject().put("t", "user").put("speaking", false))
    }

    // GeminiLiveClient.Listener: called on the WebSocket thread.

    override fun onLiveReady() {
        viewModelScope.launch {
            if (!_ui.value.running) return@launch
            readyAt = SystemClock.elapsedRealtime()
            _ui.update { it.copy(gemini = "Connected: ${it.settings.model}") }
            if (greetPending) {
                greetPending = false
                live.sendText(GREETING)
            }
        }
    }

    override fun onLiveAudio(pcm24k: ByteArray) {
        if (!modelTurnActive) {
            modelTurnActive = true
            val heardAt = lastUserVoiceAt
            lastUserVoiceAt = 0L
            if (heardAt > 0L) {
                val ms = SystemClock.elapsedRealtime() - heardAt
                if (ms in 1..15_000) recordReplyTime(ms)
            }
        }
        audio?.play(pcm24k)
    }

    override fun onLiveInterrupted() {
        modelTurnActive = false
        audio?.interrupt()
        closeOpenLines()
    }

    override fun onLiveTurnComplete() {
        modelTurnActive = false
        closeOpenLines()
        if (goAwayPending) viewModelScope.launch { refreshSession() }
    }

    override fun onLiveInputText(text: String) = appendText("You", text)

    override fun onLiveOutputText(text: String) = appendText("Robot", text)

    override fun onLiveToolCall(id: String, name: String, args: JSONObject) {
        // Answer at once: this Live model waits for every tool answer before it carries on.
        val result = try {
            RobotTools.execute(name, args, robot, audioManager)
        } catch (e: Exception) {
            JSONObject().put("error", e.message ?: e.javaClass.simpleName)
        }
        live.sendToolResponse(id, name, result)
        if (name != "idle_do_nothing") addLine("Tool", "$name $args")
    }

    override fun onLiveGoAway() {
        goAwayPending = true
        if (!modelTurnActive && !userSpeakingNow) viewModelScope.launch { refreshSession() }
    }

    override fun onLiveClosed(reason: String, canRetry: Boolean) {
        viewModelScope.launch { handleClosed(reason, canRetry) }
    }

    // AudioEngine.Events: called on the audio threads.

    override fun onMicFrame(pcm16k: ByteArray, length: Int) {
        if (useX5) x5.sendAudio(pcm16k, length) else live.sendAudio(pcm16k, length)
    }

    override fun onUserSpeech(speaking: Boolean, lastVoiceAtMs: Long) {
        userSpeakingNow = speaking
        if (!speaking && !modelTurnActive) lastUserVoiceAt = lastVoiceAtMs
        _ui.update { it.copy(userSpeaking = speaking) }
        robot.sendEvent(JSONObject().put("t", "user").put("speaking", speaking))
        if (useX5) x5.sendEvent(JSONObject().put("t", "user").put("speaking", speaking))
    }

    override fun onBotLevel(db: Float) {
        robot.sendEvent(JSONObject().put("t", "level").put("db", Math.round(db * 10f) / 10.0))
    }

    override fun onBotSpeaking(speaking: Boolean) {
        _ui.update { it.copy(botSpeaking = speaking) }
        robot.sendEvent(JSONObject().put("t", "bot").put("speaking", speaking))
        if (useX5) x5.sendEvent(JSONObject().put("t", "bot").put("speaking", speaking))
    }

    override fun onAudioError(message: String) {
        _ui.update { it.copy(error = message, notice = null) }
    }

    // ------------------------------------------------------------------ RDK X5 brain

    private fun connectX5(delayMs: Long = 0L) {
        connectJob?.cancel()
        connectJob = viewModelScope.launch {
            if (delayMs > 0) delay(delayMs)
            if (!_ui.value.running) return@launch
            val s = _ui.value.settings
            x5.connect(s.robotHost, s.brainPort, s.brainToken, greet = greetPending)
        }
    }

    /** Main thread. */
    private fun handleX5Closed(reason: String, canRetry: Boolean) {
        if (!_ui.value.running || !useX5) return
        modelTurnActive = false
        if (readyAt > 0L && SystemClock.elapsedRealtime() - readyAt > 30_000) reconnectAttempts = 0
        readyAt = 0L
        if (!canRetry || reconnectAttempts >= MAX_X5_RECONNECTS) {
            stopInternal()
            _ui.update { it.copy(gemini = "Not connected", error = reason) }
            return
        }
        reconnectAttempts++
        _ui.update { it.copy(gemini = "Reconnecting to the RDK X5 ($reconnectAttempts of $MAX_X5_RECONNECTS)…") }
        connectX5(1_000L * reconnectAttempts)
    }

    private fun testRobotThroughX5(s: AppSettings) {
        if (useX5 && x5.isOpen) {
            _ui.update { it.copy(notice = "Asking the RDK X5…", error = null) }
            x5.sendEvent(JSONObject().put("t", "test_robot"))
            return
        }
        _ui.update { it.copy(notice = "Checking the RDK X5…", error = null) }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/test_robot", post = true) }
            _ui.update {
                when {
                    result == null -> it.copy(
                        notice = null,
                        error = "No answer from the RDK X5 brain at ${s.robotHost}:${s.brainPort}. " +
                            "Check that reachy-brain is running and the phone is on the same Wi-Fi.",
                    )
                    !result.has("ok") -> it.copy(notice = null, error = result.optString("error", "Unexpected answer"))
                    result.optBoolean("ok") -> it.copy(notice = "The robot answered. It should nod now.", error = null)
                    result.optString("error").isNotEmpty() -> it.copy(notice = null, error = result.optString("error"))
                    else -> it.copy(notice = null, error = "The RDK X5 brain is running, but the robot daemon is not.")
                }
            }
        }
    }

    /** Blocking: call from a background thread. GET or POST to the X5 brain's small HTTP API. */
    private fun brainRequest(
        s: AppSettings,
        path: String,
        post: Boolean = false,
        body: JSONObject? = null,
    ): JSONObject? {
        return try {
            val builder = Request.Builder().url("http://${s.robotHost.trim()}:${s.brainPort}$path")
            if (s.brainToken.isNotBlank()) builder.header("Authorization", "Bearer ${s.brainToken.trim()}")
            when {
                body != null -> builder.post(body.toString().toRequestBody(JSON_TYPE))
                post -> builder.post("".toRequestBody(null))
                else -> builder.get()
            }
            http.newCall(builder.build()).execute().use { response ->
                val body = response.body?.string().orEmpty()
                val json = runCatching { JSONObject(body) }.getOrNull() ?: JSONObject()
                if (response.code == 401) {
                    json.put("error", "The RDK X5 refused the brain token. Check \"Brain token\" in Settings.")
                }
                json
            }
        } catch (e: Exception) {
            null
        }
    }

    private fun brainStatusText(event: JSONObject): String {
        val detail = event.optString("detail")
        return when (event.optString("brain")) {
            "online" -> "RDK X5, online: ${event.optString("online_model")}"
            "offline" -> "RDK X5, offline brain"
            "connecting" -> "RDK X5: ${detail.ifEmpty { "connecting to Gemini…" }}"
            else -> "RDK X5: ${detail.ifEmpty { "idle" }}"
        }
    }

    private fun setVoiceVolume(percent: Int) {
        runCatching {
            val max = audioManager.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL)
            audioManager.setStreamVolume(AudioManager.STREAM_VOICE_CALL, (max * percent.coerceIn(0, 100) + 50) / 100, 0)
        }
    }

    // X5BrainClient.Listener: called on the WebSocket thread.

    override fun onBrainOpen() {
        viewModelScope.launch {
            if (!_ui.value.running || !useX5) return@launch
            greetPending = false // the X5 greets once per conversation
            readyAt = SystemClock.elapsedRealtime()
            _ui.update { it.copy(gemini = "RDK X5 connected") }
        }
    }

    override fun onBrainAudio(pcm24k: ByteArray) = onLiveAudio(pcm24k)

    override fun onBrainEvent(event: JSONObject) {
        when (event.optString("t")) {
            "status" -> {
                val robotText = if (event.optBoolean("robot")) {
                    "Online (through the RDK X5)"
                } else {
                    "Robot daemon not running on the RDK X5"
                }
                _ui.update { withBrainStatus(it.copy(gemini = brainStatusText(event), robot = robotText), event) }
            }
            "user_text" -> appendText("You", event.optString("text"))
            "bot_text" -> appendText("Robot", event.optString("text"))
            "interrupted" -> onLiveInterrupted()
            "turn_complete" -> onLiveTurnComplete()
            "tool" -> {
                val name = event.optString("name")
                if (name != "idle_do_nothing") addLine("Tool", "$name ${event.optJSONObject("args") ?: JSONObject()}")
            }
            "volume" -> setVoiceVolume(event.optInt("percent", 70))
            "error" -> {
                val message = event.optString("message")
                if (message.isNotEmpty()) _ui.update { it.copy(error = message, notice = null) }
            }
            "test_robot" -> _ui.update {
                if (event.optBoolean("ok")) {
                    it.copy(notice = "The robot answered. It should nod now.", error = null)
                } else {
                    it.copy(
                        notice = null,
                        error = event.optString("error").ifEmpty { "The RDK X5 brain is running, but the robot daemon is not." },
                    )
                }
            }
            "wake" -> {
                val awake = event.optBoolean("awake", true)
                if (awake) lastUserVoiceAt = 0L // the beep that follows is not an answer to time
                _ui.update { it.copy(awake = awake) }
            }
            "set_mode" -> if (event.optBoolean("ok")) {
                _ui.update { it.copy(brainMode = event.optString("brain_mode", it.brainMode ?: "")) }
            }
            "moves" -> {
                val array = event.optJSONArray("moves")
                if (array != null && array.length() > 0) {
                    val moves = List(array.length()) { i -> array.optString(i) }.filter { it.isNotBlank() }
                    _ui.update { it.copy(moves = moves, movesLoading = false) }
                }
            }
            "action" -> _ui.update {
                if (event.optBoolean("ok")) {
                    it.copy(controlStatus = event.optString("message").ifEmpty { "Done" })
                } else {
                    it.copy(error = event.optString("error").ifEmpty { "The robot could not do that." }, notice = null)
                }
            }
        }
    }

    override fun onBrainClosed(reason: String, canRetry: Boolean) {
        viewModelScope.launch { handleX5Closed(reason, canRetry) }
    }

    // ------------------------------------------------------------------ helpers

    private fun applyRobotSettings(s: AppSettings) {
        robot.configure(s.robotHost, s.robotPort, s.bridgePort)
    }

    /** Background thread (blocking HTTP). */
    private fun refreshRobotStatus() {
        val s = _ui.value.settings
        if (s.useX5Brain) {
            if (_ui.value.running && useX5) return // the X5 pushes its status over the live link
            val status = if (s.robotHost.isBlank()) null else brainRequest(s, "/status")
            val text = when {
                s.robotHost.isBlank() -> "No RDK X5 IP set"
                status == null -> "RDK X5 brain not reachable at ${s.robotHost}:${s.brainPort}"
                !status.has("brain") -> status.optString("error", "Unexpected answer from the RDK X5")
                status.optBoolean("robot") -> "Online (through the RDK X5)"
                else -> "RDK X5 brain is up; the robot daemon is not running"
            }
            _ui.update { withBrainStatus(it.copy(robot = text), status) }
            return
        }
        val online = robot.isOnline()
        robot.reachable = online
        _ui.update { it.copy(robot = robotStatusText(s, online)) }
    }

    private fun robotStatusText(s: AppSettings, online: Boolean): String = when {
        s.robotHost.isBlank() -> "No robot IP set: voice only"
        online -> "Online at ${s.robotHost}:${s.robotPort}"
        else -> "Not reachable at ${s.robotHost}:${s.robotPort}"
    }

    private fun recordReplyTime(ms: Long) {
        val average = synchronized(replyTimes) {
            replyTimes.add(ms)
            if (replyTimes.size > 10) replyTimes.removeAt(0)
            replyTimes.sum() / replyTimes.size
        }
        _ui.update { it.copy(lastReplyMs = ms, avgReplyMs = average) }
    }

    /** Transcripts arrive in small pieces: add them to the speaker's open line. */
    private fun appendText(who: String, text: String) {
        _ui.update { state ->
            val lines = state.lines
            val last = lines.lastOrNull()
            val updated = if (last != null && last.who == who && last.open) {
                lines.dropLast(1) + last.copy(text = last.text + text)
            } else {
                lines + Line(who, text, open = true)
            }
            state.copy(lines = updated.takeLast(MAX_LINES))
        }
    }

    private fun addLine(who: String, text: String) {
        _ui.update { state -> state.copy(lines = (state.lines + Line(who, text)).takeLast(MAX_LINES)) }
    }

    private fun closeOpenLines() {
        _ui.update { state ->
            if (state.lines.none { it.open }) state
            else state.copy(lines = state.lines.map { if (it.open) it.copy(open = false) else it })
        }
    }

    companion object {
        private const val MAX_RECONNECTS = 5
        private const val MAX_X5_RECONNECTS = 10
        private const val MAX_LINES = 120
        private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
        private const val OLD_BRAIN =
            "The RDK X5 brain did not understand this. Update the brain on the X5 to version 0.2."
        private const val GREETING =
            "(The user just pressed Start. Greet them warmly in one short sentence and ask how you can help.)"
    }
}
