package org.polylect.app

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.SystemClock
import java.io.ByteArrayOutputStream
import kotlin.math.abs
import kotlin.math.max

/**
 * Microphone capture on the one supported configuration (PR20, T27).
 *
 * `AudioRecord` is wrapped behind [Recorder] so the UI can be tested with
 * a scripted recorder. Nothing here writes a file: samples stay in memory
 * for the lifetime of one attempt (HC-7).
 */
interface Recorder {
    /** Record at most [maxSeconds] and return the raw PCM16 bytes. */
    fun record(maxSeconds: Double): Pcm16Take
}

/** Why a recording could not start. */
class RecorderError(
    val reason: String,
) : Exception(reason)

/** One AudioRecord setting the recorder can try. */
data class RecordConfig(
    val source: Int,
    val sampleRate: Int,
)

/** The documented primary setting first, then device fallbacks. */
object RecordConfigs {
    fun candidates(): List<RecordConfig> =
        listOf(
            // PR20's documented configuration.
            RecordConfig(AudioConfig.AUDIO_SOURCE, AudioConfig.SAMPLE_RATE),
            // Some devices reject VOICE_RECOGNITION or 48 kHz; try the
            // plain microphone and common rates before giving up.
            RecordConfig(MediaRecorder.AudioSource.MIC, AudioConfig.SAMPLE_RATE),
            RecordConfig(AudioConfig.AUDIO_SOURCE, 44_100),
            RecordConfig(MediaRecorder.AudioSource.MIC, 44_100),
            RecordConfig(MediaRecorder.AudioSource.MIC, 16_000),
        )
}

/** The real `AudioRecord` recorder. */
class MicrophoneRecorder : Recorder {
    override fun record(maxSeconds: Double): Pcm16Take {
        val failures = mutableListOf<String>()
        for (config in RecordConfigs.candidates()) {
            try {
                return recordWith(config, maxSeconds)
            } catch (failure: SecurityException) {
                throw RecorderError("没有麦克风权限，请在系统设置里允许 Polylect 使用麦克风")
            } catch (failure: RecorderError) {
                failures += "${config.source}@${config.sampleRate}: ${failure.reason}"
            } catch (failure: RuntimeException) {
                failures +=
                    "${config.source}@${config.sampleRate}: " +
                        (failure.message ?: failure.javaClass.simpleName)
            }
        }
        throw RecorderError("麦克风无法打开（" + failures.joinToString("；") + "）")
    }

    @SuppressLint("MissingPermission")
    private fun recordWith(config: RecordConfig, maxSeconds: Double): Pcm16Take {
        val minBuffer =
            AudioRecord.getMinBufferSize(
                config.sampleRate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioConfig.ENCODING,
            )
        if (minBuffer <= 0) {
            throw RecorderError("不支持该采样率")
        }
        val chunkBytes = config.sampleRate * AudioConfig.BYTES_PER_SAMPLE / 10
        val capacity = max(minBuffer, chunkBytes * 2)
        val record =
            AudioRecord(
                config.source,
                config.sampleRate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioConfig.ENCODING,
                capacity,
            )
        try {
            // The three effects are off because the source is
            // `VOICE_RECOGNITION`/`MIC` and no `AcousticEchoCanceler`,
            // `AutomaticGainControl` or `NoiseSuppressor` is ever
            // attached; adding any of them would change the contour.
            if (record.state != AudioRecord.STATE_INITIALIZED) {
                throw RecorderError("初始化失败")
            }
            val out = ByteArrayOutputStream(capacity)
            val buffer = ByteArray(chunkBytes)
            val limit = (maxSeconds * config.sampleRate).toInt()
            var samples = 0
            var lastError = 0
            try {
                record.startRecording()
            } catch (failure: IllegalStateException) {
                throw RecorderError("无法启动录音")
            }
            val deadline =
                SystemClock.elapsedRealtime() +
                    ((maxSeconds + 1.0) * 1000.0).toLong()
            var zeroReads = 0
            try {
                while (samples < limit && SystemClock.elapsedRealtime() < deadline) {
                    val read = record.read(buffer, 0, buffer.size)
                    if (read < 0) {
                        lastError = read
                        break
                    }
                    if (read == 0) {
                        // Some devices briefly return 0 before the first
                        // buffer is ready; do not turn that into an
                        // instant "no audio" failure.
                        zeroReads += 1
                        if (zeroReads >= 100) break
                        try {
                            Thread.sleep(5)
                        } catch (interrupted: InterruptedException) {
                            Thread.currentThread().interrupt()
                            throw RecorderError("录音被中断")
                        }
                        continue
                    }
                    zeroReads = 0
                    out.write(buffer, 0, read)
                    samples += read / AudioConfig.BYTES_PER_SAMPLE
                }
            } finally {
                try {
                    record.stop()
                } catch (_: IllegalStateException) {
                    // The stream may already have stopped after an error.
                }
            }
            if (out.size() == 0) {
                val suffix = if (lastError != 0) "（错误码 $lastError）" else ""
                throw RecorderError("没有读到音频$suffix")
            }
            return Pcm16Take(out.toByteArray(), config.sampleRate)
        } finally {
            record.release()
        }
    }
}

/** Trim leading and trailing near-silence, keeping a small margin. */
fun trimSilence(take: Pcm16Take, marginMillis: Int = 60): Pcm16Take {
    val samples = take.samples()
    val peak = samples.maxOfOrNull { abs(it) } ?: 0.0
    if (peak <= 0.0) return take
    val threshold = peak * 0.05
    val first = samples.indexOfFirst { abs(it) > threshold }
    val last = samples.indexOfLast { abs(it) > threshold }
    if (first < 0 || last < 0) return take
    val margin = marginMillis * take.sampleRate / 1000
    val start = max(0, first - margin)
    val end = minOf(samples.size, last + margin)
    return Pcm16Take(take.bytes.copyOfRange(start * 2, end * 2), take.sampleRate)
}