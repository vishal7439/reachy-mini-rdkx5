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
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** One line of the on-screen conversation. who is "You", "Robot" or "Tool". */
data class Line(val who: String, val text: String, val open: Boolean = false)

/** A voice style of the RDK X5 brain (0.4): normal, small, cute, gentle or playful robot. */
data class VoiceChoice(val style: String, val label: String)

val DEFAULT_VOICES = listOf(
    VoiceChoice("normal", "Normal"),
    VoiceChoice("small", "Small robot"),
    VoiceChoice("cute", "Cute robot"),
    VoiceChoice("gentle", "Gentle robot"),
    VoiceChoice("playful", "Playful robot"),
)

data class UiState(
    val settings: AppSettings = AppSettings(),
    val running: Boolean = false,
    /** What the RDK X5 brain is doing, e.g. "Online: Groq openai/gpt-oss-20b". */
    val brain: String = "Not connected",
    val robot: String = "Looking for the robot…",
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
    // Added in 0.3: automatic connection and voice styles.
    /** The RDK X5 brain answers at settings.robotHost. */
    val connected: Boolean = false,
    /** The app is searching this Wi-Fi for the robot. */
    val searching: Boolean = false,
    /** The voice style the X5 uses (brain 0.4 or newer); null until it has told us. */
    val voiceStyle: String? = null,
    val voices: List<VoiceChoice> = DEFAULT_VOICES,
)

/**
 * Runs the conversation: phone mic -> RDK X5 brain (Groq online, local models offline) -> phone
 * speaker. The X5 also moves the robot. Since 0.3 the app finds the robot, connects and starts
 * talking by itself, and keeps reconnecting while the robot is off or restarting.
 */
class ConversationViewModel(app: Application) : AndroidViewModel(app),
    AudioEngine.Events, X5BrainClient.Listener {

    /** Short timeouts for the brain's small HTTP API. */
    private val http = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(6, TimeUnit.SECONDS)
        .writeTimeout(6, TimeUnit.SECONDS)
        .build()

    /** Same connection pool, no read timeout and a keep-alive ping, for the long WebSocket. */
    private val wsHttp = http.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    private val audioManager = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val x5 = X5BrainClient(wsHttp, this)
    private val finder = RobotFinder(http)

    private val _ui = MutableStateFlow(UiState(settings = AppSettings.load(app)))
    val ui: StateFlow<UiState> = _ui.asStateFlow()

    // Changed on the main thread only.
    @Volatile private var audio: AudioEngine? = null
    private var connectJob: Job? = null
    private var reconnectAttempts = 0
    private var greetPending = false
    private var readyAt = 0L

    // Touched from the network and audio threads.
    @Volatile private var modelTurnActive = false
    @Volatile private var userSpeakingNow = false
    @Volatile private var lastUserVoiceAt = 0L
    private val replyTimes = ArrayList<Long>() // guarded by itself

    // 0.3: automatic connection.
    @Volatile private var foreground = false
    @Volatile private var micGranted = false
    /** Stop was pressed (or the token was refused): no automatic start until Start is pressed. */
    @Volatile private var userStopped = false
    @Volatile private var failures = 0
    @Volatile private var lastSearchAt = 0L
    private val watchLock = Mutex()

    init {
        // Like IrisArm: keep asking the robot at its saved address, and find it if it moved.
        viewModelScope.launch(Dispatchers.IO) {
            while (isActive) {
                try {
                    watchRobot()
                } catch (e: Exception) {
                    // never let the watcher die
                }
                delay(if (_ui.value.connected) WATCH_CONNECTED_MS else WATCH_SEARCHING_MS)
            }
        }
    }

    // ------------------------------------------------------------------ app on screen (0.3)

    /** The app came to the screen. micGranted: the microphone permission is already given. */
    fun onForeground(granted: Boolean) {
        foreground = true
        micGranted = granted
        viewModelScope.launch(Dispatchers.IO) { watchRobot() }
    }

    /** The microphone permission was answered. */
    fun onMicPermission(granted: Boolean) {
        micGranted = granted
        if (!granted) showError("The microphone permission is needed so the robot can hear you.")
    }

    /** The app left the screen: Android gives background apps a silent mic, so the talk ends. */
    fun onBackground() {
        foreground = false
        if (_ui.value.running) {
            stopInternal()
            _ui.update { it.copy(brain = "Paused while the app is in the background") }
        }
    }

    // ------------------------------------------------------------------ buttons

    fun start() {
        userStopped = false
        startTalking(auto = false)
    }

    private fun startTalking(auto: Boolean) {
        if (_ui.value.running) return
        val s = _ui.value.settings
        if (s.robotHost.isBlank()) {
            if (!auto) {
                _ui.update {
                    it.copy(
                        error = "The app has not found the robot yet. Turn the RDK X5 on, or enter its IP address in Settings.",
                        notice = null,
                    )
                }
            }
            return
        }
        val engine = AudioEngine(getApplication(), this)
        engine.muteMicWhileBotSpeaks = s.muteWhileSpeaking
        try {
            engine.start()
        } catch (e: Exception) {
            _ui.update { it.copy(error = e.message ?: "The microphone or speaker could not be opened.", notice = null) }
            if (auto) userStopped = true // do not keep trying a broken mic by itself
            return
        }
        audio = engine
        reconnectAttempts = 0
        readyAt = 0L
        greetPending = s.greetOnStart
        modelTurnActive = false
        lastUserVoiceAt = 0L
        _ui.update {
            it.copy(
                running = true,
                brain = "Connecting to the RDK X5…",
                echoCanceller = engine.echoCancellerActive,
                lines = emptyList(),
                notice = if (auto) "The robot is on: talking started by itself. Press Stop to end it." else null,
                error = null,
            )
        }
        connectX5() // the X5 wakes the robot itself
    }

    fun stop() {
        userStopped = true
        if (!_ui.value.running) return
        stopInternal()
        _ui.update { it.copy(brain = "Not connected") }
    }

    /** Checks the daemon through the X5, then plays Pollen's "yes1" nod. */
    fun testRobot() {
        val s = controlSettings() ?: return
        if (x5.isOpen) {
            _ui.update { it.copy(notice = "Asking the RDK X5…", error = null) }
            x5.sendEvent(JSONObject().put("t", "test_robot"))
            return
        }
        _ui.update { it.copy(notice = "Checking the RDK X5…", error = null) }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/test_robot", post = true) }
            _ui.update {
                when {
                    result == null -> it.copy(notice = null, error = noAnswer(s))
                    !result.has("ok") -> it.copy(notice = null, error = result.optString("error", "Unexpected answer"))
                    result.optBoolean("ok") -> it.copy(notice = "The robot answered. It should nod now.", error = null)
                    result.optString("error").isNotEmpty() -> it.copy(notice = null, error = result.optString("error"))
                    else -> it.copy(notice = null, error = "The RDK X5 brain is running, but the robot daemon is not.")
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
                        error = "EMERGENCY STOP NOT CONFIRMED: no answer from the RDK X5. Press the e-stop button or unplug the servo power now!",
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
        if (s.robotHost.isBlank() || _ui.value.movesLoading) return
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

    // ------------------------------------------------------------------ 0.3: voice styles (brain 0.4)

    /** Asks the X5 which voice styles it has and which one it uses. */
    fun loadVoices() {
        val s = _ui.value.settings
        if (s.robotHost.isBlank()) return
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/voice") } ?: return@launch
            val array = result.optJSONArray("voices") ?: return@launch
            val voices = List(array.length()) { i -> array.optJSONObject(i) }
                .filterNotNull()
                .map { VoiceChoice(it.optString("style"), it.optString("label")) }
                .filter { it.style.isNotBlank() }
            _ui.update {
                it.copy(
                    voices = voices.ifEmpty { DEFAULT_VOICES },
                    voiceStyle = result.optString("voice_style").ifEmpty { it.voiceStyle },
                )
            }
        }
    }

    /** Normal, small, cute, gentle or playful robot: the X5 uses it from the next reply and saves it. */
    fun setVoiceStyle(style: String) {
        val s = controlSettings() ?: return
        _ui.update { it.copy(controlStatus = "Changing the voice…") }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) { brainRequest(s, "/voice?style=$style", post = true) }
            _ui.update {
                when {
                    result == null -> it.copy(controlStatus = "", notice = null, error = noAnswer(s))
                    result.optBoolean("ok") -> it.copy(
                        voiceStyle = result.optString("voice_style", style),
                        controlStatus = "Voice: ${result.optString("label", style)}" +
                            if (result.optBoolean("saved")) " (saved on the RDK X5)" else "",
                    )
                    else -> it.copy(
                        controlStatus = "",
                        notice = null,
                        error = result.optString("error").ifEmpty { OLD_BRAIN_VOICES },
                    )
                }
            }
        }
    }

    /** The settings, if the control buttons can be used with them; otherwise shows why not. */
    private fun controlSettings(): AppSettings? {
        val s = _ui.value.settings
        if (s.robotHost.isBlank()) {
            _ui.update {
                it.copy(error = "The app has not found the robot yet. Turn the RDK X5 on, or enter its IP address in Settings.", notice = null)
            }
            return null
        }
        return s
    }

    private fun noAnswer(s: AppSettings) =
        "No answer from the RDK X5 brain at ${s.robotHost}:${s.brainPort}. " +
            "Check that the robot is on and the phone is on the same Wi-Fi."

    private fun modeName(mode: String) = when (mode) {
        "auto" -> "Auto (Groq when possible)"
        "online" -> "Online (Groq)"
        "offline" -> "Offline (on the RDK X5)"
        else -> mode
    }

    /** Copies the brain status fields (pushed or from GET /status) into the screen state. */
    private fun withBrainStatus(state: UiState, status: JSONObject?): UiState {
        if (status == null || !status.has("brain")) return state
        return state.copy(
            brainMode = if (status.has("brain_mode")) status.optString("brain_mode") else state.brainMode,
            estop = status.optBoolean("estop", false),
            wakeWord = status.optString("wake_word", ""),
            awake = status.optBoolean("awake", true),
            voiceStyle = if (status.has("voice_style")) status.optString("voice_style") else state.voiceStyle,
        )
    }

    fun saveSettings(newSettings: AppSettings) {
        val app = getApplication<Application>()
        val before = _ui.value.settings
        newSettings.save(app)
        val saved = AppSettings.load(app)
        audio?.muteMicWhileBotSpeaks = saved.muteWhileSpeaking
        val linkChanged = saved.brainPort != before.brainPort || saved.brainToken != before.brainToken ||
            saved.robotHost != before.robotHost
        if (linkChanged) {
            failures = 0
            lastSearchAt = 0L
            userStopped = false // new address or token: allowed to connect by itself again
        }
        _ui.update {
            it.copy(
                settings = saved,
                connected = if (linkChanged) false else it.connected,
                error = null,
                notice = if (it.running && linkChanged) {
                    "Saved. Press Stop, then Start, to use the new settings."
                } else {
                    "Settings saved."
                },
            )
        }
        viewModelScope.launch(Dispatchers.IO) { watchRobot() }
    }

    fun showError(message: String) {
        _ui.update { it.copy(error = message, notice = null) }
    }

    fun dismissMessages() {
        _ui.update { it.copy(error = null, notice = null) }
    }

    override fun onCleared() {
        stopInternal()
        http.dispatcher.executorService.shutdown()
        http.connectionPool.evictAll()
        super.onCleared()
    }

    // ------------------------------------------------------------------ 0.3: finding and watching the robot

    /** Background thread. Called every 2 s while not connected, every 5 s while connected. */
    private suspend fun watchRobot() {
        if (!watchLock.tryLock()) return // a check or a search is already running
        try {
            watchOnce()
        } finally {
            watchLock.unlock()
        }
    }

    private suspend fun watchOnce() {
        val s = _ui.value.settings
        if (_ui.value.running && x5.isOpen) {
            failures = 0 // the X5 pushes its status over the live link
            if (!_ui.value.connected) _ui.update { it.copy(connected = true) }
            return
        }
        val status = if (s.robotHost.isBlank()) null else brainRequest(s, "/status")
        if (status != null && status.has("brain")) {
            failures = 0
            val robotText = if (status.optBoolean("robot")) {
                "Online (through the RDK X5)"
            } else {
                "RDK X5 brain is up; the robot daemon is not running"
            }
            _ui.update {
                withBrainStatus(
                    it.copy(
                        connected = true,
                        searching = false,
                        robot = robotText,
                        brain = if (it.running) it.brain else brainStatusText(status),
                    ),
                    status,
                )
            }
            withContext(Dispatchers.Main) {
                if (autoStartAllowed()) startTalking(auto = true)
            }
            return
        }
        failures++
        val tokenRefused = status != null && status.optString("error").contains("token")
        val text = when {
            s.robotHost.isBlank() && s.autoFind -> "Looking for the robot on this Wi-Fi…"
            s.robotHost.isBlank() -> "No RDK X5 IP set"
            tokenRefused -> status!!.optString("error")
            else -> "Not reachable at ${s.robotHost}:${s.brainPort}"
        }
        _ui.update { it.copy(connected = false, robot = text) }
        if (tokenRefused || !s.autoFind) return
        val due = SystemClock.elapsedRealtime() - lastSearchAt > SEARCH_EVERY_MS
        if ((s.robotHost.isBlank() || failures >= FAILURES_BEFORE_SEARCH) && due) search(s)
    }

    private fun autoStartAllowed(): Boolean {
        val state = _ui.value
        return state.settings.autoTalk && !state.running && !userStopped && foreground && micGranted &&
            state.settings.robotHost.isNotBlank()
    }

    /** Looks for the brain on the phone's local networks and saves its new address. */
    private suspend fun search(s: AppSettings) {
        lastSearchAt = SystemClock.elapsedRealtime()
        _ui.update { it.copy(searching = true) }
        val host = try {
            finder.find(s.brainPort, s.robotHost.ifBlank { null })
        } catch (e: Exception) {
            null
        }
        _ui.update { it.copy(searching = false) }
        if (host == null || host == s.robotHost) return
        val updated = _ui.value.settings.copy(robotHost = host)
        updated.save(getApplication())
        failures = 0
        _ui.update { it.copy(settings = updated, notice = "Found the robot at $host.", error = null) }
        watchOnce()
    }

    // ------------------------------------------------------------------ RDK X5 brain

    private fun connectX5(delayMs: Long = 0L) {
        connectJob?.cancel()
        connectJob = viewModelScope.launch {
            if (delayMs > 0) delay(delayMs)
            if (!_ui.value.running) return@launch
            val s = _ui.value.settings // read again: the address may have been found again meanwhile
            x5.connect(s.robotHost, s.brainPort, s.brainToken, greet = greetPending)
        }
    }

    /** Main thread. Like IrisArm, keeps trying for as long as the robot is off or restarting. */
    private fun handleX5Closed(reason: String, canRetry: Boolean) {
        if (!_ui.value.running) return
        modelTurnActive = false
        if (readyAt > 0L && SystemClock.elapsedRealtime() - readyAt > 30_000) reconnectAttempts = 0
        readyAt = 0L
        if (!canRetry) {
            // A wrong token or another phone: trying again cannot help.
            stopInternal()
            userStopped = true
            _ui.update { it.copy(brain = "Not connected", connected = false, error = reason) }
            return
        }
        reconnectAttempts++
        _ui.update { it.copy(brain = "Waiting for the robot… (try $reconnectAttempts)", connected = false) }
        connectX5((1_000L * reconnectAttempts).coerceAtMost(RECONNECT_MAX_MS))
    }

    private fun stopInternal() {
        connectJob?.cancel()
        connectJob = null
        x5.close()
        audio?.stop()
        audio = null
        modelTurnActive = false
        userSpeakingNow = false
        _ui.update { it.copy(running = false, userSpeaking = false, botSpeaking = false) }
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
                val text = response.body?.string().orEmpty()
                val json = runCatching { JSONObject(text) }.getOrNull() ?: JSONObject()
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
            "online" -> detail.ifEmpty { "Online: ${event.optString("online_model")}" }
            "offline" -> detail.ifEmpty { "Offline brain" }
            "connecting" -> detail.ifEmpty { "Connecting…" }
            else -> detail.ifEmpty { "Idle" }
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
            if (!_ui.value.running) return@launch
            greetPending = false // the X5 greets once per conversation
            readyAt = SystemClock.elapsedRealtime()
            _ui.update { it.copy(brain = "RDK X5 connected", connected = true) }
        }
    }

    override fun onBrainAudio(pcm24k: ByteArray) {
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

    override fun onBrainEvent(event: JSONObject) {
        when (event.optString("t")) {
            "status" -> {
                val robotText = if (event.optBoolean("robot")) {
                    "Online (through the RDK X5)"
                } else {
                    "Robot daemon not running on the RDK X5"
                }
                _ui.update { withBrainStatus(it.copy(brain = brainStatusText(event), robot = robotText), event) }
            }
            "user_text" -> appendText("You", event.optString("text"))
            "bot_text" -> appendText("Robot", event.optString("text"))
            "interrupted" -> {
                modelTurnActive = false
                audio?.interrupt()
                closeOpenLines()
            }
            "turn_complete" -> {
                modelTurnActive = false
                closeOpenLines()
            }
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
            "set_voice" -> if (event.optBoolean("ok")) {
                _ui.update { it.copy(voiceStyle = event.optString("voice_style", it.voiceStyle ?: "")) }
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

    // AudioEngine.Events: called on the audio threads.

    override fun onMicFrame(pcm16k: ByteArray, length: Int) {
        x5.sendAudio(pcm16k, length)
    }

    override fun onUserSpeech(speaking: Boolean, lastVoiceAtMs: Long) {
        userSpeakingNow = speaking
        if (!speaking && !modelTurnActive) lastUserVoiceAt = lastVoiceAtMs
        _ui.update { it.copy(userSpeaking = speaking) }
        x5.sendEvent(JSONObject().put("t", "user").put("speaking", speaking))
    }

    override fun onBotLevel(db: Float) {
        // The X5 times the head sway from the voice it sends; nothing to forward.
    }

    override fun onBotSpeaking(speaking: Boolean) {
        _ui.update { it.copy(botSpeaking = speaking) }
        x5.sendEvent(JSONObject().put("t", "bot").put("speaking", speaking))
    }

    override fun onAudioError(message: String) {
        _ui.update { it.copy(error = message, notice = null) }
    }

    // ------------------------------------------------------------------ helpers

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
        private const val MAX_LINES = 120
        private const val WATCH_SEARCHING_MS = 2_000L
        private const val WATCH_CONNECTED_MS = 5_000L
        private const val FAILURES_BEFORE_SEARCH = 3
        private const val SEARCH_EVERY_MS = 20_000L
        private const val RECONNECT_MAX_MS = 3_000L
        private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
        private const val OLD_BRAIN =
            "The RDK X5 brain did not understand this. Update the brain on the X5 to version 0.2 or newer."
        private const val OLD_BRAIN_VOICES =
            "Voice styles need brain 0.4 on the RDK X5."
    }
}
