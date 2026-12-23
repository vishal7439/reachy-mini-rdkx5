package com.irisrobonium.reachyx5

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import android.os.SystemClock
import java.util.ArrayDeque
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min

/**
 * The phone is the robot's ears and voice.
 *
 *  - Mic: 16 kHz through VOICE_COMMUNICATION with the phone's echo canceller and noise suppressor,
 *    so the robot hears you even while it is talking, and you can interrupt it.
 *  - Speaker: 24 kHz (the RDK X5's voice) on the loudspeaker. Flushed at once when the X5 says it was interrupted.
 *  - A small loudness detector: tells the robot when you start/stop talking, and times each reply.
 *  - Speech loudness every 50 ms, sent when the sound actually leaves the speaker (for head sway).
 */
class AudioEngine(context: Context, private val events: Events) {

    interface Events {
        fun onMicFrame(pcm16k: ByteArray, length: Int)
        fun onUserSpeech(speaking: Boolean, lastVoiceAtMs: Long)
        fun onBotLevel(db: Float)
        fun onBotSpeaking(speaking: Boolean)
        fun onAudioError(message: String)
    }

    @Volatile var muteMicWhileBotSpeaks: Boolean = false

    @Volatile var echoCancellerActive: Boolean = false
        private set

    private val audioManager = context.applicationContext.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private var record: AudioRecord? = null
    private var track: AudioTrack? = null
    private var echoCanceller: AcousticEchoCanceler? = null
    private var noiseSuppressor: NoiseSuppressor? = null
    private var workers: List<Thread> = emptyList()

    @Volatile private var running = false
    @Volatile private var flushRequested = false
    @Volatile private var botSpeaking = false

    private val playQueue = LinkedBlockingQueue<ByteArray>()
    private val lock = Any()
    private var framesWritten = 0L                       // guarded by lock
    private val levelMarks = ArrayDeque<LevelMark>()    // guarded by lock

    private class LevelMark(val frame: Long, val db: Float)

    /** Opens the mic and speaker. Throws if the phone refuses (the message is shown to the user). */
    @SuppressLint("MissingPermission") // the Activity asks for RECORD_AUDIO before calling start()
    fun start() {
        if (running) return
        try {
            audioManager.mode = AudioManager.MODE_IN_COMMUNICATION
            routeToLoudspeaker()

            val rec = createRecorder()
            record = rec
            if (AcousticEchoCanceler.isAvailable()) {
                echoCanceller = runCatching { AcousticEchoCanceler.create(rec.audioSessionId) }.getOrNull()
                echoCanceller?.let { runCatching { it.setEnabled(true) } }
            }
            if (NoiseSuppressor.isAvailable()) {
                noiseSuppressor = runCatching { NoiseSuppressor.create(rec.audioSessionId) }.getOrNull()
                noiseSuppressor?.let { runCatching { it.setEnabled(true) } }
            }
            echoCancellerActive = echoCanceller?.let { runCatching { it.enabled }.getOrDefault(false) } ?: false

            val trk = createTrack()
            track = trk

            playQueue.clear()
            synchronized(lock) {
                framesWritten = 0L
                levelMarks.clear()
            }
            flushRequested = false
            botSpeaking = false
            running = true
            trk.play()
            rec.startRecording()
            if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                throw IllegalStateException("The microphone is busy. Close other apps that use it and try again.")
            }
            workers = listOf(
                thread(name = "robot-mic", isDaemon = true) { micLoop(rec) },
                thread(name = "robot-speaker", isDaemon = true) { playLoop(trk) },
                thread(name = "robot-levels", isDaemon = true) { levelLoop(trk) },
            )
        } catch (e: Exception) {
            running = false
            releaseAll()
            restoreAudioMode()
            throw e
        }
    }

    fun stop() {
        if (!running) return
        running = false
        workers.forEach { runCatching { it.join(500) } }
        workers = emptyList()
        releaseAll()
        restoreAudioMode()
        botSpeaking = false
    }

    /** Queue the robot's voice (24 kHz PCM16) for playback. */
    fun play(pcm24k: ByteArray) {
        if (running) playQueue.offer(pcm24k)
    }

    /** Barge-in: drop everything not yet heard. */
    fun interrupt() {
        playQueue.clear()
        flushRequested = true
    }

    // ------------------------------------------------------------------ setup

    @SuppressLint("MissingPermission")
    private fun createRecorder(): AudioRecord {
        val minBytes = AudioRecord.getMinBufferSize(IN_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,
            IN_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            max(minBytes, IN_RATE * 2 / 5), // at least 200 ms
        )
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            throw IllegalStateException("The microphone could not be opened.")
        }
        return rec
    }

    private fun createTrack(): AudioTrack {
        val minBytes = AudioTrack.getMinBufferSize(OUT_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val trk = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setSampleRate(OUT_RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setBufferSizeInBytes(max(minBytes, OUT_RATE * 2 / 5)) // at least 200 ms
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        if (trk.state != AudioTrack.STATE_INITIALIZED) {
            trk.release()
            throw IllegalStateException("The speaker could not be opened.")
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            // Start sound after 50 ms is buffered instead of the whole buffer: the reply is heard sooner.
            runCatching { trk.setStartThresholdInFrames(HOP_BYTES / 2) }
        }
        return trk
    }

    private fun releaseAll() {
        record?.let { r ->
            runCatching { r.stop() }
            runCatching { r.release() }
        }
        track?.let { t ->
            runCatching {
                t.pause()
                t.flush()
            }
            runCatching { t.release() }
        }
        echoCanceller?.let { runCatching { it.release() } }
        noiseSuppressor?.let { runCatching { it.release() } }
        record = null
        track = null
        echoCanceller = null
        noiseSuppressor = null
        playQueue.clear()
    }

    // ------------------------------------------------------------------ threads

    private fun micLoop(rec: AudioRecord) {
        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
        val frame = ShortArray(IN_FRAME)
        val bytes = ByteArray(IN_FRAME * 2)
        var voicedFrames = 0
        var silentFrames = 0
        var speaking = false
        var lastVoiceAt = 0L
        var floorDb = -60f
        var errors = 0
        while (running) {
            val n = rec.read(frame, 0, IN_FRAME)
            if (n <= 0) {
                if (n < 0 && ++errors == 25) events.onAudioError("The microphone stopped working (error $n). Press Stop, then Start.")
                sleepQuietly(20)
                continue
            }
            errors = 0
            var sum = 0.0
            for (i in 0 until n) {
                val s = frame[i].toInt()
                sum += (s * s).toDouble()
                bytes[2 * i] = (s and 0xFF).toByte()
                bytes[2 * i + 1] = ((s shr 8) and 0xFF).toByte()
            }
            val db = dbfs(sum / n)
            val now = SystemClock.elapsedRealtime()

            // Background level of the room: follows quiet moments at once, rises slowly.
            floorDb = if (db < floorDb) db else floorDb + (if (speaking) 0.002f else 0.02f) * (db - floorDb)
            floorDb = floorDb.coerceIn(-90f, -35f)
            // While the robot talks, only clearly louder sound counts as you (echo leftovers stay below this).
            val startDb = max(if (botSpeaking) VAD_START_DB_WHILE_BOT else VAD_START_DB, floorDb + 12f)
            val endDb = max(VAD_END_DB, floorDb + 6f)
            when {
                db > startDb -> {
                    voicedFrames++
                    silentFrames = 0
                    lastVoiceAt = now
                }
                db < endDb -> {
                    silentFrames++
                    voicedFrames = 0
                }
                else -> voicedFrames = 0
            }
            if (!speaking && voicedFrames >= 2) {
                speaking = true
                events.onUserSpeech(true, lastVoiceAt)
            } else if (speaking && silentFrames >= 10) {
                speaking = false
                events.onUserSpeech(false, lastVoiceAt)
            }
            if (muteMicWhileBotSpeaks && botSpeaking) java.util.Arrays.fill(bytes, 0, n * 2, 0.toByte())
            events.onMicFrame(bytes, n * 2)
        }
    }

    private fun playLoop(trk: AudioTrack) {
        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
        var errors = 0
        while (running) {
            if (flushRequested) doFlush(trk)
            val chunk = try {
                playQueue.poll(20, TimeUnit.MILLISECONDS)
            } catch (e: InterruptedException) {
                break
            } ?: continue
            var offset = 0
            while (offset < chunk.size && running && !flushRequested) {
                val length = min(HOP_BYTES, chunk.size - offset) and 0x7FFFFFFE // whole 16-bit samples only
                if (length <= 0) break
                var sum = 0.0
                var i = offset
                while (i + 1 < offset + length) {
                    val s = (chunk[i].toInt() and 0xFF) or (chunk[i + 1].toInt() shl 8)
                    sum += (s * s).toDouble()
                    i += 2
                }
                val db = dbfs(sum / (length / 2))
                val startFrame = synchronized(lock) { framesWritten }
                val written = trk.write(chunk, offset, length)
                if (written <= 0) {
                    if (written < 0 && ++errors == 25) events.onAudioError("The speaker stopped working (error $written). Press Stop, then Start.")
                    break
                }
                errors = 0
                synchronized(lock) {
                    levelMarks.addLast(LevelMark(startFrame + written / 4, db)) // middle of this 50 ms hop
                    framesWritten += written / 2
                }
                offset += written
            }
        }
    }

    private fun doFlush(trk: AudioTrack) {
        flushRequested = false
        playQueue.clear()
        runCatching {
            trk.pause()
            trk.flush()
        }
        synchronized(lock) {
            levelMarks.clear()
            framesWritten = trk.playbackHeadPosition.toLong() and 0xFFFFFFFFL // 0 after flush()
        }
        runCatching { trk.play() }
    }

    private fun levelLoop(trk: AudioTrack) {
        var lastActiveAt = 0L
        val due = ArrayList<Float>(4)
        while (running) {
            val head = trk.playbackHeadPosition.toLong() and 0xFFFFFFFFL
            due.clear()
            val pending = synchronized(lock) {
                while (levelMarks.isNotEmpty() && levelMarks.peekFirst()!!.frame <= head) {
                    due.add(levelMarks.pollFirst()!!.db)
                }
                framesWritten - head
            }
            for (db in due) events.onBotLevel(db)

            val now = SystemClock.elapsedRealtime()
            if (pending > 0 || playQueue.isNotEmpty()) lastActiveAt = now
            val speakingNow = now - lastActiveAt < 250
            if (speakingNow != botSpeaking) {
                botSpeaking = speakingNow
                events.onBotSpeaking(speakingNow)
            }
            if (!sleepQuietly(20)) break
        }
    }

    // ------------------------------------------------------------------ routing

    private fun routeToLoudspeaker() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val speaker = audioManager.availableCommunicationDevices
                .firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            if (speaker != null) audioManager.setCommunicationDevice(speaker)
        } else {
            setSpeakerphoneLegacy(true)
        }
    }

    private fun restoreAudioMode() {
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                audioManager.clearCommunicationDevice()
            } else {
                setSpeakerphoneLegacy(false)
            }
            audioManager.mode = AudioManager.MODE_NORMAL
        }
    }

    @Suppress("DEPRECATION")
    private fun setSpeakerphoneLegacy(on: Boolean) {
        audioManager.isSpeakerphoneOn = on
    }

    private fun sleepQuietly(ms: Long): Boolean = try {
        Thread.sleep(ms)
        true
    } catch (e: InterruptedException) {
        false
    }

    private fun dbfs(meanSquare: Double): Float =
        (10.0 * log10(meanSquare / (32768.0 * 32768.0) + 1e-10)).toFloat()

    companion object {
        private const val IN_RATE = 16_000
        private const val IN_FRAME = 640            // 40 ms at 16 kHz
        private const val OUT_RATE = 24_000
        private const val HOP_BYTES = 2_400         // 50 ms at 24 kHz, 16-bit mono
        private const val VAD_START_DB = -42f
        private const val VAD_START_DB_WHILE_BOT = -30f
        private const val VAD_END_DB = -50f
    }
}
