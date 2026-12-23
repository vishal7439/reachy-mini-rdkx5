# Reachy X5: the Android voice app (0.3)

This Android app is the voice of the Reachy Mini clone. It runs on the Oppo F27, which stands behind the robot.

The phone is only the robot's ears and mouth. It streams its echo-cancelled microphone to the RDK X5 over Wi-Fi and plays the voice the X5 sends back. The X5 runs the whole brain: Groq when there is internet, the local models when there isn't, and it moves the servos. The Groq key stays on the X5 and never comes to the phone. You need the [voice brain](../../brain/README.md) running on the X5.

- **Ears and voice:** the phone's microphone (with its echo canceller and noise suppressor) and its loudspeaker.
- **Brain:** the RDK X5 (Groq online, local models offline).
- **Body:** the X5 moves the robot itself while it talks, and when you press a button in the Controls tab.
- **On screen:** connection status, a live transcript and the reply time (from your last word to the robot's first sound).

## New in 0.3: connects by itself, voice picker, no Gemini

- **Connects by itself, like IrisArm.** Open the app and turn the robot on, in either order. The app keeps asking the robot at its saved address. As soon as the brain answers, the Connection line says **connected** and the conversation starts by itself. If the robot is restarted, or the Wi-Fi drops, the app keeps waiting and reconnects as soon as the robot is back.
- **Finds the robot if its address changes.** If the robot does not answer at its saved address three times in a row, the app searches the phone's Wi-Fi (or the phone's own hotspot) for it and saves the new address. The search only asks each address for the brain's plain page, which needs no token, so the brain token is never sent to any other device.
- **Voice picker.** The Controls tab has a **Voice** row: **Normal, Small robot, Cute robot, Gentle robot, Playful robot**. The X5 uses the new voice from the next sentence and remembers it after a reboot. The highlighted button is the voice the X5 reports. This needs brain 0.4.
- **Gemini is gone from the phone.** The old direct mode (the phone talking to Gemini with its own key) has been removed. The old Gemini key, model and voice settings are deleted from the phone the first time 0.3 starts.
- **Start and Stop still work.** **Stop talking** ends the conversation and the app will not start it again by itself until you press **Start talking**. Leaving the app pauses the conversation (Android gives background apps a silent microphone); coming back starts it again.

You can turn both automatic parts off in Settings.

## From 0.2: brain mode, controls and "Hey Reachy"

- **Brain: Auto / Online / Offline:** three buttons under Start. The RDK X5 switches at once, even in the middle of a conversation, and remembers the choice after a reboot. The highlighted button is the mode the X5 reports.
- **Controls tab:** the buttons work any time, without starting a conversation.
  - **EMERGENCY STOP:** every servo goes limp at once. All moves are refused until you press **Wake up**.
  - **Voice:** the five voice styles (new in 0.3).
  - **Robot:** Wake up, Sleep, Stop moves, Listen now, Nod, Dance and a random Emotion.
  - **Head:** up, down, left, right and centre. Left and right are the robot's own.
  - **Body:** turn left, centre, turn right.
  - **Antennas:** up, rest, wiggle.
  - **All moves:** every recorded move the robot has (about 80 from Pollen's emotions library). The list comes live from the X5.
- **Wake word:** when the X5 has its wake word on, say **"Hey Reachy"**. The robot beeps, raises its antennas and listens. After 20 s of quiet it waits for its name again. **Listen now** does the same without the phrase.

The app's emergency stop needs the X5, the brain and the daemon to be running. The hardware e-stop button on the servo power is the real safety stop. The software cannot see that button, so after using it: press **EMERGENCY STOP** in the app, release the button, then press **Wake up**.

## What you need

- Android Studio (Ladybug 2024.2 or newer). It comes with the Java 17+ it needs.
- The Oppo F27 and a USB cable.
- The RDK X5 with the brain service installed (0.4 for the voice picker), its IP address and the `PHONE_TOKEN` from its `brain.env`.

## Build and install

1. In Android Studio choose **File > Open** and pick the `android/ReachyX5App` folder of this repository.
2. Wait for **Gradle sync** to finish. The first time, it downloads Gradle 8.11.1, the Android Gradle plugin 8.7.3, Kotlin 2.0.21, Jetpack Compose and OkHttp. If Studio asks to install Android SDK Platform 35, accept. If it offers to upgrade the Android Gradle plugin, you can accept or skip.
3. On the phone, turn on developer mode: **Settings > About device > Version**, then tap **Build number** seven times. Then open **Developer options** (on ColorOS it is usually under **Settings > Additional settings**) and turn on **USB debugging**. If the install is blocked, also turn on **Install via USB** there.
4. Plug the phone in, accept the "Allow USB debugging" prompt, pick the phone in the device list and press **Run**.

0.3 installs over 0.2 and keeps the robot address and brain token you already saved.

The robot finder was compiled and tested on its own, and every other file was checked for syntax; the full build happens in Android Studio. If Studio shows an error, please open an issue with its text.

## First run

1. Turn the RDK X5 on and wait for the brain to start (about 30 s after boot).
2. Open the app and allow the microphone.
3. If this phone has never connected before, Settings opens by itself. Enter the **Brain token** (the `PHONE_TOKEN` from brain.env). You can leave the IP address empty: the app finds the robot on the Wi-Fi by itself and fills it in. Press **Save**.
4. Within a few seconds the Connection line says **connected to 192.168.x.x**, the robot says hello and you can talk.

From then on you only open the app and turn the robot on.

## Settings

| Setting | Default | What it does |
|---|---|---|
| RDK X5 IP address | empty | Filled in by itself when the app finds the robot. `hostname -I` on the X5 shows it. |
| Brain port | 8765 | The X5 brain's port (`LISTEN_PORT` in brain.env). |
| Brain token | empty | Must match `PHONE_TOKEN` in the X5's brain.env. |
| Start talking by itself when the robot is found | on | Off: the app still connects and shows the status, but you press **Start talking** yourself. |
| Find the robot if its address changes | on | Off: the app only uses the address you typed. |
| Mute mic while the robot talks | off | Turn on if the robot hears its own voice and keeps interrupting itself. You can no longer interrupt it then. |
| Robot says hello on Start | on | A short greeting when a conversation starts. |

## Keeping the token safe

- No key or token is in the source code or the APK. The brain token is typed into the app and kept in the app's private storage.
- Cloud backup is off for this app (`allowBackup="false"`), so the token is not copied anywhere.
- The Groq key never leaves the RDK X5.
- Do not share screenshots of the Settings screen, and do not paste the token into Discord or GitHub.
- The brain is plain HTTP on your own Wi-Fi. Use it only on your home network or the phone's own hotspot.

## Making replies faster

- Keep the phone close to the router, on 5 GHz, or use the phone's own hotspot for the X5.
- Watch the **Reply time** line: it measures from your last word to the first sound.
- The X5's log shows where the time goes (the "Reply timing" line).

## If something goes wrong

| What you see | What to do |
|---|---|
| Connection: waiting for the robot | Is the X5 on and on the same Wi-Fi? Is the brain running (`systemctl status reachy-brain`)? |
| Connection: searching this Wi-Fi… for a long time | The phone and the X5 are on different networks, or a guest Wi-Fi blocks devices from seeing each other. Enter the IP in Settings. |
| "The RDK X5 refused the brain token" | Copy `PHONE_TOKEN` from brain.env into **Brain token** again. The app will not retry until you save the token. |
| "Another phone connected to the RDK X5 brain" | Only one phone can be the robot's voice. Close the app on the other phone, then press **Start talking**. |
| "Voice styles need brain 0.4" | Install brain 0.4 on the X5. |
| The robot keeps interrupting itself | Turn on **Mute mic while the robot talks**. |
| Too quiet | Use the phone's volume keys while the app is open (they set the call volume the app uses). |
| Echo canceller: not on this phone | Turn on **Mute mic while the robot talks**. |

## If Android Studio cannot open the project

Create a new project with **Empty Activity** (Compose), package `com.irisrobonium.reachyx5`, minimum SDK 26. Copy the six `.kt` files from `app/src/main/java/com/irisrobonium/reachyx5/` into it, and add these to the app's `build.gradle.kts` dependencies:

```kotlin
implementation("com.squareup.okhttp3:okhttp:4.12.0")
implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.8.7")
```

Then copy the three `<uses-permission>` lines and the `allowBackup`, `usesCleartextTraffic` and `windowSoftInputMode` attributes from this project's `AndroidManifest.xml`.

## Files

| File | What it does |
|---|---|
| `MainActivity.kt` | Screen, buttons, Settings dialog, voice picker, microphone permission. |
| `ConversationViewModel.kt` | Watches for the robot, starts and runs the conversation, reconnects, the control and voice buttons. |
| `RobotFinder.kt` | Finds the brain on the phone's Wi-Fi or hotspot when its address changes (new in 0.3). |
| `X5BrainClient.kt` | The link to the RDK X5 brain: mic audio out, robot voice and events in. |
| `AudioEngine.kt` | Echo-cancelled mic, loudspeaker playback, barge-in. |
| `AppSettings.kt` | Saved settings. Deletes the old Gemini settings. |

Removed in 0.3: `GeminiLiveClient.kt`, `RobotTools.kt` and `RobotClient.kt` (the old direct Gemini mode).
