# Reachy X5: the Android voice app

This Android app is the voice of the Reachy Mini clone. It runs on the Oppo F27, which stands behind the robot.

It works in two ways, chosen in Settings:

- **RDK X5 brain (default, recommended):** the phone is only the robot's ears and mouth. It streams its echo-cancelled microphone to the RDK X5 over Wi-Fi, and the X5 runs the brain: Gemini Live when there is internet, small local models when there isn't. The Gemini key stays on the X5. You need the `reachy_x5_brain` service running on the X5 (see its README).
- **Direct:** the phone talks to Gemini itself with your key, and sends the robot moves to the X5. This is how the first version worked, and it is still there: turn off **Use the RDK X5 as the brain**.

The rest of this section describes the direct mode; in X5 mode the X5 does the same work.

- **Ears and voice:** the phone's microphone (with its echo canceller and noise suppressor) and its loudspeaker.
- **Brain:** Gemini Live. The phone talks to Google directly, with no server in between, which is the fastest path.
- **Body:** when Gemini decides to move (an emotion, a dance, looking left, following your face, going to sleep), the app sends the command to the RDK X5 at once. It uses the same REST API as Pollen's Reachy Mini daemon (port 8000).
- **Head sway:** while the robot talks, the app sends speech loudness every 50 ms over UDP (port 8766). The X5 can then sway the head in time with the voice, like the real Reachy Mini. See `PROTOCOL.md`.
- **On screen:** connection status, a live transcript, and the reply time (from your last word to the robot's first sound).

The personality prompt, the tool names, the emotion list and the emotion-to-move mapping follow Pollen Robotics' own conversation app, so the clone reacts the way the real robot does (see `NOTICE`).

## New in 0.2: brain mode, controls and "Hey Reachy"

These need the RDK X5 brain 0.2 and **Use the RDK X5 as the brain** turned on. Direct mode works as before.

- **Brain: Auto / Online / Offline:** three buttons under Start. The RDK X5 switches at once, even in the middle of a conversation, and remembers the choice after a reboot. The highlighted button is the mode the X5 reports.
- **Controls tab:** the buttons work any time, without starting a conversation.
  - **EMERGENCY STOP:** every servo goes limp at once. All moves are refused until you press **Wake up**.
  - **Robot:** Wake up, Sleep, Stop moves, Listen now, Nod, Dance and a random Emotion.
  - **Head:** up, down, left, right and centre. Left and right are the robot's own.
  - **Body:** turn left, centre, turn right.
  - **Antennas:** up, rest, wiggle.
  - **All moves:** every recorded move the robot has (about 80 from Pollen's emotions library). The list comes live from the X5.
- **Wake word:** when the X5 has its wake word on, press **Start talking**, then say **"Hey Reachy"**. The robot beeps, raises its antennas and listens. After 20 s of quiet it waits for its name again. The status card shows "say "Hey Reachy"" or "listening". **Listen now** does the same without the phrase.

The app's emergency stop needs the X5, the brain and the daemon to be running. Keep the hardware e-stop switch on the servo power as well.

## What you need

- Android Studio (Ladybug 2024.2 or newer). It comes with the Java 17+ it needs.
- The Oppo F27 and a USB cable.
- A Gemini API key from Google AI Studio (https://aistudio.google.com/apikey). The default model, `gemini-3.1-flash-live-preview`, is on the free tier.

## Build and install

1. Unzip `ReachyX5App.zip`. In Android Studio choose **File > Open** and pick the `ReachyX5App` folder.
2. Wait for **Gradle sync** to finish. The first time, it downloads Gradle 8.11.1, the Android Gradle plugin 8.7.3, Kotlin 2.0.21, Jetpack Compose and OkHttp. If Studio asks to install Android SDK Platform 35, accept. If it offers to upgrade the Android Gradle plugin, you can accept or skip.
3. On the phone, turn on developer mode: **Settings > About device > Version**, then tap **Build number** seven times. Then open **Developer options** (on ColorOS it is usually under **Settings > Additional settings**) and turn on **USB debugging**. If the install is blocked, also turn on **Install via USB** there.
4. Plug the phone in, accept the "Allow USB debugging" prompt, pick the phone in the device list and press **Run**.

The project could not be built where it was written, because that workspace cannot reach Google's Maven repository, so the first full build happens on your PC. Every file was reviewed by hand, and all the code except the screen was compiled against the Android SDK, with stand-ins for the libraries. If Android Studio shows an error, please open an issue in this repository.

## First run with the RDK X5 brain

1. Start the brain on the X5 (`brain/` in this repository, see its README) and note the X5's IP address and the `PHONE_TOKEN` from its `brain.env`.
2. In the app, Settings opens by itself. Keep **Use the RDK X5 as the brain** on, enter the **RDK X5 IP address** and the **Brain token**, and press **Save**.
3. Press **Start talking** and allow the microphone. The Brain line shows **RDK X5, online** (or **offline brain** without internet), and the robot says hello.

**Test robot (nod)** now asks the X5, which checks its daemon and plays the nod.

## First run in direct mode

1. Turn off **Use the RDK X5 as the brain** in Settings. Paste your Gemini API key and press **Save**. Leave **Robot IP** empty to try the voice on its own first.
2. Press **Start talking** and allow the microphone. The robot says hello.
3. Talk normally. You can interrupt it while it speaks.

Keep the app on screen while you talk. The screen stays on, and leaving the app ends the conversation (Android gives background apps a silent microphone).

## Connecting the robot

This section is for **direct mode** only. On this robot the daemon listens only on the board (port 8100), and the phone reaches the robot through the X5 brain. That is the RDK X5 brain mode above.

1. Put the phone and the RDK X5 on the same Wi-Fi network (5 GHz if you can).
2. On the X5, Pollen's daemon must listen on the network, not only on the board itself. Start it with `--fastapi-host 0.0.0.0` (by default it binds to 127.0.0.1 unless it runs as the wireless version). Before the PCA9685 servo backend exists, you can test with Pollen's mock-up backend: `reachy-mini-daemon --mockup-sim --fastapi-host 0.0.0.0`. The API has no password, so use it only on your own network.
3. In the app's Settings, enter the X5's IP address (`hostname -I` on the X5 shows it). Keep daemon port 8000 and events port 8766.
4. Press **Test robot (nod)**. The app checks `/api/daemon/status` and plays Pollen's `yes1` nod. The emotions and dances come from Pollen's Hugging Face dataset, so the X5 needs internet the first time each move is played.

The Robot line on screen says **Online** when the daemon answers. If the robot is offline, Gemini is told that nothing moved, so it will not pretend to dance.

## Settings

| Setting | Default | What it does |
|---|---|---|
| Use the RDK X5 as the brain | on | On: the X5 runs the brain and moves the robot. Off: direct mode. |
| RDK X5 IP address | empty | The X5 on your Wi-Fi (same field as Robot IP). |
| Brain port | 8765 | The X5 brain's port (`LISTEN_PORT` in brain.env). |
| Brain token | empty | Must match `PHONE_TOKEN` in the X5's brain.env. |
| Gemini API key | empty | Direct mode only. Your key, saved only in this app's private storage on the phone. |
| Token URL | empty | Optional. If set, the app gets a short-lived token from this URL (your X5) and does not use the key. |
| Model | `gemini-3.1-flash-live-preview` | Free-tier Live model. `gemini-3.8-live` is Google's newer Live model. |
| Voice | `Puck` | Gemini voice, for example Puck, Kore, Charon, Aoede, Fenrir, Leda, Orus or Zephyr. |
| Robot IP | empty | The RDK X5. Leave empty for voice only. |
| Daemon port | 8000 | Pollen's daemon REST API. |
| Events port | 8766 | UDP events for head sway (see `PROTOCOL.md`). |
| Pause before the robot replies | 500 ms | How long you must be quiet before Gemini answers. Lower is faster, but it may cut you off. |
| Mute mic while the robot talks | off | Turn on if the robot hears its own voice and keeps interrupting itself. You can no longer interrupt it then. |
| Robot says hello on Start | on | A short greeting when the session opens. |

## Keeping the key safe

- The key is not in the source code or the APK. It is typed into the app and kept in the app's private storage.
- Cloud backup is off for this app (`allowBackup="false"`), so the key is not copied anywhere.
- Do not share screenshots of the Settings screen, and do not paste the key into Discord or GitHub.
- Later, the X5 can hold the key and hand the phone short-lived tokens (the **Token URL** setting). Then the phone never stores the real key at all.

## Free tier notes

- On the free tier, Google may use what you send to improve its products, so do not use it for private conversations. Rate limits apply, and AI Studio shows them for your key.
- Gemini Live connections are time-limited. The app compresses older context and resumes the same conversation on a fresh connection by itself, so long talks keep going.

## Making replies faster

- Lower **Pause before the robot replies** to 300 or 400 ms.
- Keep the phone close to the router, on 5 GHz.
- Watch the **Reply time** line: it measures from your last word to the first sound.
- The prompt keeps answers to one or two sentences, like Pollen's.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Gemini ended the session: API key not valid" | Check the key in Settings. |
| "... is not found ... or is not supported" | Check the model name. |
| Robot: Not reachable | Same Wi-Fi? Right IP? Daemon running with `--fastapi-host 0.0.0.0`? |
| The robot keeps interrupting itself | Turn on **Mute mic while the robot talks**. |
| Too quiet | Use the phone's volume keys while the app is open (they set the call volume the app uses). |
| Echo canceller: not on this phone | Turn on **Mute mic while the robot talks**. |

## If Android Studio cannot open the project

Create a new project with **Empty Activity** (Compose), package `com.irisrobonium.reachyx5`, minimum SDK 26. Copy the seven `.kt` files from `app/src/main/java/com/irisrobonium/reachyx5/` into it, and add these to the app's `build.gradle.kts` dependencies:

```kotlin
implementation("com.squareup.okhttp3:okhttp:4.12.0")
implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.8.7")
```

Then copy the three `<uses-permission>` lines and the `allowBackup`, `usesCleartextTraffic` and `windowSoftInputMode` attributes from this project's `AndroidManifest.xml`.

## Files

| File | What it does |
|---|---|
| `MainActivity.kt` | Screen, buttons, Settings dialog, microphone permission. |
| `ConversationViewModel.kt` | Runs a conversation: mic to Gemini to speaker, tool calls to the robot, reconnects. |
| `GeminiLiveClient.kt` | Gemini Live over a WebSocket (setup, audio, transcripts, tools, session resumption). Direct mode. |
| `X5BrainClient.kt` | The link to the RDK X5 brain: mic audio out, robot voice and events in. |
| `AudioEngine.kt` | Echo-cancelled mic, loudspeaker playback, barge-in, loudness for head sway. |
| `RobotTools.kt` | Personality prompt, the robot's tools, the emotion-to-move mapping. |
| `RobotClient.kt` | HTTP calls to Pollen's daemon and UDP events to the X5. |
| `AppSettings.kt` | Saved settings. |

## Next steps (on the RDK X5)

1. ~~A PCA9685 backend for Pollen's daemon~~: done (`daemon/` in this repository). The real moves drive the MG90S servos.
2. ~~An event bridge for head sway~~: done inside the X5 brain, which sways the head from the robot's own voice.
3. The IMU in the head (on the bench now, on I2C bus 0) as the robot's IMU node.
4. ~~A token server~~: in X5 mode the key never leaves the X5.
5. A camera tool (the IMX219 on the X5), so you can ask "what do you see?".
