package com.irisrobonium.reachyx5

import android.Manifest
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import org.json.JSONObject

class MainActivity : ComponentActivity() {

    private val vm: ConversationViewModel by viewModels()

    private val askMic = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) vm.start() else vm.showError("The microphone permission is needed so the robot can hear you.")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        volumeControlStream = AudioManager.STREAM_VOICE_CALL // volume keys change the robot's voice
        setContent {
            AppTheme {
                Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    val ui by vm.ui.collectAsState()
                    MainScreen(
                        ui = ui,
                        onStart = ::startConversation,
                        onStop = vm::stop,
                        onTestRobot = vm::testRobot,
                        onSaveSettings = vm::saveSettings,
                        onDismissMessage = vm::dismissMessages,
                        onSetMode = vm::setBrainMode,
                        onAction = vm::action,
                        onLoadMoves = vm::loadMoves,
                    )
                }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        // Leaving the app ends the conversation: Android gives background apps a silent mic anyway.
        if (!isChangingConfigurations) vm.stop()
    }

    private fun startConversation() {
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (granted) vm.start() else askMic.launch(Manifest.permission.RECORD_AUDIO)
    }
}

@Composable
private fun AppTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val context = LocalContext.current
    val colors = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
            if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        dark -> darkColorScheme()
        else -> lightColorScheme()
    }
    MaterialTheme(colorScheme = colors, content = content)
}

@Composable
private fun MainScreen(
    ui: UiState,
    onStart: () -> Unit,
    onStop: () -> Unit,
    onTestRobot: () -> Unit,
    onSaveSettings: (AppSettings) -> Unit,
    onDismissMessage: () -> Unit,
    onSetMode: (String) -> Unit = {},
    onAction: (String, JSONObject) -> Unit = { _, _ -> },
    onLoadMoves: () -> Unit = {},
) {
    var showSettings by remember { mutableStateOf(false) }
    var tab by remember { mutableStateOf(0) } // 0 = Conversation, 1 = Controls (RDK X5 brain only)
    LaunchedEffect(Unit) {
        // First run: nothing to talk with yet, so open Settings.
        val needsSetup = if (ui.settings.useX5Brain) {
            ui.settings.robotHost.isBlank()
        } else {
            ui.settings.apiKey.isBlank() && ui.settings.tokenUrl.isBlank()
        }
        if (needsSetup) showSettings = true
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Reachy X5",
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.weight(1f),
            )
            TextButton(onClick = { showSettings = true }) { Text("Settings") }
        }

        StatusCard(ui)

        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            if (ui.running) {
                Button(
                    onClick = onStop,
                    modifier = Modifier.weight(1f),
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                ) { Text("Stop") }
            } else {
                Button(onClick = onStart, modifier = Modifier.weight(1f)) { Text("Start talking") }
            }
            OutlinedButton(onClick = onTestRobot, modifier = Modifier.weight(1f)) { Text("Test robot (nod)") }
        }

        val x5 = ui.settings.useX5Brain
        if (x5) {
            ModeSwitch(current = ui.brainMode, onSelect = onSetMode)
        }

        val message = ui.error ?: ui.notice
        if (message != null) {
            MessageCard(message = message, isError = ui.error != null, onDismiss = onDismissMessage)
        }

        if (x5) {
            TabRow(selectedTabIndex = tab) {
                Tab(selected = tab == 0, onClick = { tab = 0 }, text = { Text("Conversation") })
                Tab(selected = tab == 1, onClick = { tab = 1 }, text = { Text("Controls") })
            }
        } else {
            Text("Conversation", style = MaterialTheme.typography.titleMedium)
        }
        if (x5 && tab == 1) {
            ControlsPanel(
                ui = ui,
                onAction = onAction,
                onLoadMoves = onLoadMoves,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
            )
        } else {
            Transcript(
                lines = ui.lines,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                hint = if (x5 && ui.wakeWord.isNotEmpty()) {
                    "Press Start talking, then say \"${ui.wakeWord}\"."
                } else {
                    "Press Start talking and say hello."
                },
            )
        }
    }

    if (showSettings) {
        SettingsDialog(
            initial = ui.settings,
            onDismiss = { showSettings = false },
            onSave = {
                onSaveSettings(it)
                showSettings = false
            },
        )
    }
}

@Composable
private fun StatusCard(ui: UiState) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            StatusRow("Brain", ui.gemini)
            StatusRow("Robot", ui.robot)
            StatusRow(
                "Echo canceller",
                when (ui.echoCanceller) {
                    null -> "checked when you press Start"
                    true -> "on"
                    false -> "not on this phone: turn on \"Mute mic while the robot talks\""
                },
            )
            StatusRow(
                "Reply time",
                ui.lastReplyMs?.let { "last $it ms, average ${ui.avgReplyMs} ms" } ?: "measured after you speak",
            )
            if (ui.settings.useX5Brain && ui.wakeWord.isNotEmpty()) {
                StatusRow(
                    "Wake word",
                    when {
                        !ui.running -> "say \"${ui.wakeWord}\" after Start talking"
                        ui.awake -> "listening"
                        else -> "say \"${ui.wakeWord}\""
                    },
                )
            }
            if (ui.estop) {
                StatusRow("Emergency stop", "ON: the servos are limp")
            }
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Indicator(if (ui.userSpeaking) "You: talking" else "You: quiet", ui.userSpeaking)
                Indicator(if (ui.botSpeaking) "Robot: talking" else "Robot: quiet", ui.botSpeaking)
            }
        }
    }
}

@Composable
private fun StatusRow(label: String, value: String) {
    Row {
        Text("$label: ", fontWeight = FontWeight.SemiBold)
        Text(value)
    }
}

@Composable
private fun Indicator(label: String, active: Boolean) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(
            modifier = Modifier
                .size(12.dp)
                .clip(CircleShape)
                .background(if (active) Color(0xFF2E7D32) else Color(0xFF9E9E9E)),
        )
        Spacer(modifier = Modifier.width(6.dp))
        Text(label)
    }
}

@Composable
private fun MessageCard(message: String, isError: Boolean, onDismiss: () -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = if (isError) {
                MaterialTheme.colorScheme.errorContainer
            } else {
                MaterialTheme.colorScheme.secondaryContainer
            },
        ),
    ) {
        Row(
            modifier = Modifier.padding(start = 16.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(message, modifier = Modifier.weight(1f))
            TextButton(onClick = onDismiss) { Text("OK") }
        }
    }
}

@Composable
private fun Transcript(lines: List<Line>, modifier: Modifier, hint: String = "Press Start talking and say hello.") {
    if (lines.isEmpty()) {
        Box(modifier = modifier, contentAlignment = Alignment.Center) {
            Text(hint, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    } else {
        // Newest at the bottom, and the list stays pinned to it while text streams in.
        LazyColumn(
            modifier = modifier,
            reverseLayout = true,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(lines.asReversed()) { line -> LineBubble(line) }
        }
    }
}

@Composable
private fun LineBubble(line: Line) {
    val colors = MaterialTheme.colorScheme
    val (bubbleColor, textColor) = when (line.who) {
        "You" -> colors.primaryContainer to colors.onPrimaryContainer
        "Robot" -> colors.surfaceVariant to colors.onSurfaceVariant
        else -> colors.tertiaryContainer to colors.onTertiaryContainer
    }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(bubbleColor)
            .padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Text(line.who, style = MaterialTheme.typography.labelMedium, color = textColor)
        Text(line.text.trim(), color = textColor)
    }
}

@Composable
private fun SettingsDialog(initial: AppSettings, onDismiss: () -> Unit, onSave: (AppSettings) -> Unit) {
    var apiKey by remember { mutableStateOf(initial.apiKey) }
    var tokenUrl by remember { mutableStateOf(initial.tokenUrl) }
    var model by remember { mutableStateOf(initial.model) }
    var voice by remember { mutableStateOf(initial.voice) }
    var robotHost by remember { mutableStateOf(initial.robotHost) }
    var robotPort by remember { mutableStateOf(initial.robotPort.toString()) }
    var bridgePort by remember { mutableStateOf(initial.bridgePort.toString()) }
    var silenceMs by remember { mutableStateOf(initial.silenceMs.toString()) }
    var mute by remember { mutableStateOf(initial.muteWhileSpeaking) }
    var greet by remember { mutableStateOf(initial.greetOnStart) }
    var useX5 by remember { mutableStateOf(initial.useX5Brain) }
    var brainPort by remember { mutableStateOf(initial.brainPort.toString()) }
    var brainToken by remember { mutableStateOf(initial.brainToken) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Settings") },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                SwitchRow("Use the RDK X5 as the brain", useX5) { useX5 = it }
                Text(
                    if (useX5) {
                        "The RDK X5 runs the brain (Gemini online, local models offline) and keeps the Gemini key. " +
                            "This phone is its microphone and speaker."
                    } else {
                        "This phone talks to Gemini directly with your key, and sends robot moves to the RDK X5."
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (useX5) {
                    OutlinedTextField(
                        value = robotHost,
                        onValueChange = { robotHost = it.trim() },
                        label = { Text("RDK X5 IP address") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                        supportingText = { Text("Run hostname -I on the X5 to see it.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(
                            value = brainPort,
                            onValueChange = { brainPort = it.filter(Char::isDigit) },
                            label = { Text("Brain port") },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.weight(1f),
                        )
                        OutlinedTextField(
                            value = bridgePort,
                            onValueChange = { bridgePort = it.filter(Char::isDigit) },
                            label = { Text("Events port") },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.weight(1f),
                        )
                    }
                    OutlinedTextField(
                        value = brainToken,
                        onValueChange = { brainToken = it.trim() },
                        label = { Text("Brain token") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        supportingText = { Text("The PHONE_TOKEN from brain.env on the X5.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                } else {
                    OutlinedTextField(
                        value = apiKey,
                        onValueChange = { apiKey = it.trim() },
                        label = { Text("Gemini API key") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        supportingText = { Text("Saved only inside this app on this phone.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = tokenUrl,
                        onValueChange = { tokenUrl = it.trim() },
                        label = { Text("Token URL (optional)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                        supportingText = { Text("Your RDK X5 can hand out short-lived tokens. When set, the key above is not used.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = model,
                        onValueChange = { model = it.trim() },
                        label = { Text("Model") },
                        singleLine = true,
                        supportingText = { Text("Free tier: ${AppSettings.DEFAULT_MODEL}. Newer: gemini-3.8-live") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = voice,
                        onValueChange = { voice = it.trim() },
                        label = { Text("Voice") },
                        singleLine = true,
                        supportingText = { Text("For example Puck, Kore, Charon, Aoede, Fenrir, Leda, Orus or Zephyr.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = robotHost,
                        onValueChange = { robotHost = it.trim() },
                        label = { Text("Robot IP (RDK X5)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                        supportingText = { Text("Leave empty to talk without the robot.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(
                            value = robotPort,
                            onValueChange = { robotPort = it.filter(Char::isDigit) },
                            label = { Text("Daemon port") },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.weight(1f),
                        )
                        OutlinedTextField(
                            value = bridgePort,
                            onValueChange = { bridgePort = it.filter(Char::isDigit) },
                            label = { Text("Events port") },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.weight(1f),
                        )
                    }
                    OutlinedTextField(
                        value = silenceMs,
                        onValueChange = { silenceMs = it.filter(Char::isDigit) },
                        label = { Text("Pause before the robot replies (ms)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        supportingText = { Text("Lower is faster but may cut you off. Try 300 to 800.") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
                SwitchRow("Mute mic while the robot talks", mute) { mute = it }
                SwitchRow("Robot says hello on Start", greet) { greet = it }
            }
        },
        confirmButton = {
            TextButton(
                onClick = {
                    onSave(
                        AppSettings(
                            apiKey = apiKey,
                            tokenUrl = tokenUrl,
                            model = model,
                            voice = voice,
                            robotHost = robotHost,
                            robotPort = robotPort.toIntOrNull()?.takeIf { it in 1..65535 } ?: 8000,
                            bridgePort = bridgePort.toIntOrNull()?.takeIf { it in 1..65535 } ?: 8766,
                            silenceMs = silenceMs.toIntOrNull()?.coerceIn(100, 3000) ?: 500,
                            muteWhileSpeaking = mute,
                            greetOnStart = greet,
                            useX5Brain = useX5,
                            brainPort = brainPort.toIntOrNull()?.takeIf { it in 1..65535 } ?: 8765,
                            brainToken = brainToken,
                        )
                    )
                },
            ) { Text("Save") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun SwitchRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(label, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}

// ------------------------------------------------------------------ 0.2: brain mode switch and Controls tab

private val SmallButtonPadding = PaddingValues(horizontal = 6.dp, vertical = 8.dp)

/** Auto / Online / Offline. The highlighted one is the mode the RDK X5 reports. */
@Composable
private fun ModeSwitch(current: String?, onSelect: (String) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Brain:", fontWeight = FontWeight.SemiBold)
        for ((mode, label) in listOf("auto" to "Auto", "online" to "Online", "offline" to "Offline")) {
            if (mode == current) {
                Button(
                    onClick = { onSelect(mode) },
                    modifier = Modifier.weight(1f),
                    contentPadding = SmallButtonPadding,
                ) { Text(label, maxLines = 1) }
            } else {
                OutlinedButton(
                    onClick = { onSelect(mode) },
                    modifier = Modifier.weight(1f),
                    contentPadding = SmallButtonPadding,
                ) { Text(label, maxLines = 1) }
            }
        }
    }
}

/** Every robot action as a button. The RDK X5 brain does the moving; the phone only asks. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ControlsPanel(
    ui: UiState,
    onAction: (String, JSONObject) -> Unit,
    onLoadMoves: () -> Unit,
    modifier: Modifier,
) {
    LaunchedEffect(Unit) {
        if (ui.moves.isEmpty()) onLoadMoves()
    }
    val act = { name: String -> onAction(name, JSONObject()) }
    val head = { direction: String -> onAction("head", JSONObject().put("direction", direction)) }
    val body = { yaw: Int -> onAction("body", JSONObject().put("yaw", yaw)) }
    val antennas = { pose: String -> onAction("antennas", JSONObject().put("pose", pose)) }

    Column(
        modifier = modifier.verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Button(
            onClick = { act("emergency_stop") },
            modifier = Modifier
                .fillMaxWidth()
                .height(64.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFC62828), contentColor = Color.White),
        ) {
            Text("EMERGENCY STOP", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        }
        if (ui.estop) {
            Text(
                "Emergency stop is on: every servo is limp and moves are refused. Press Wake up to use the robot again.",
                color = MaterialTheme.colorScheme.error,
            )
        }
        if (ui.controlStatus.isNotEmpty()) {
            Text(ui.controlStatus, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }

        SectionTitle("Robot")
        ButtonRow("Wake up" to { act("wake_up") }, "Sleep" to { act("sleep") }, "Stop moves" to { act("stop") })
        ButtonRow(
            "Listen now" to { act("listen") },
            "Nod" to { act("nod") },
            "Dance" to { act("dance") },
            "Emotion" to { onAction("play_emotion", JSONObject().put("emotion", "random")) },
        )

        SectionTitle("Head (the robot's left and right)")
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Spacer(modifier = Modifier.weight(1f))
            ControlButton("Up", Modifier.weight(1f)) { head("up") }
            Spacer(modifier = Modifier.weight(1f))
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ControlButton("Left", Modifier.weight(1f)) { head("left") }
            ControlButton("Centre", Modifier.weight(1f)) { head("front") }
            ControlButton("Right", Modifier.weight(1f)) { head("right") }
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Spacer(modifier = Modifier.weight(1f))
            ControlButton("Down", Modifier.weight(1f)) { head("down") }
            Spacer(modifier = Modifier.weight(1f))
        }

        SectionTitle("Body")
        ButtonRow("Turn left" to { body(45) }, "Centre" to { body(0) }, "Turn right" to { body(-45) })

        SectionTitle("Antennas")
        ButtonRow("Up" to { antennas("up") }, "Rest" to { antennas("rest") }, "Wiggle" to { antennas("wiggle") })

        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "All moves (${ui.moves.size})",
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.weight(1f),
            )
            TextButton(onClick = onLoadMoves) { Text(if (ui.movesLoading) "Loading…" else "Reload") }
        }
        if (ui.moves.isEmpty()) {
            Text(
                "The list comes from the robot on the RDK X5. Press Reload if it stays empty.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            for (move in ui.moves) {
                OutlinedButton(
                    onClick = { onAction("play_move", JSONObject().put("move", move)) },
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                ) { Text(move.replace('_', ' '), maxLines = 1) }
            }
        }
        Spacer(modifier = Modifier.height(8.dp))
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(text, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
}

@Composable
private fun ButtonRow(vararg buttons: Pair<String, () -> Unit>) {
    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((label, onClick) in buttons) {
            ControlButton(label, Modifier.weight(1f), onClick)
        }
    }
}

@Composable
private fun ControlButton(label: String, modifier: Modifier, onClick: () -> Unit) {
    OutlinedButton(onClick = onClick, modifier = modifier, contentPadding = SmallButtonPadding) {
        Text(label, maxLines = 1, style = MaterialTheme.typography.labelLarge)
    }
}
