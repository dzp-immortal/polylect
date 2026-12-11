package org.polylect.app

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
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

/** The real `AudioRecord` recorder. */
class MicrophoneRecorder : Recorder {
    @SuppressLint("MissingPermission")
    override fun record(maxSeconds: Double): Pcm16Take {
        val minBuffer =
            AudioRecord.getMinBufferSize(
                AudioConfig.SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioConfig.ENCODING,
            )
        if (minBuffer <= 0) {
            throw RecorderError("这个设备不支持 48 kHz 单声道录音")
        }
        val capacity =
            max(
                minBuffer,
                AudioConfig.SAMPLE_RATE * AudioConfig.BYTES_PER_SAMPLE / 10,
            )
        val record =
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION,
                AudioConfig.SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioConfig.ENCODING,
                capacity,
            )
        try {
            // The three effects are off because the source is
            // `VOICE_RECOGNITION` and no `AcousticEchoCanceler`,
            // `AutomaticGainControl` or `NoiseSuppressor` is ever
            // attached; adding any of them would change the contour.
            if (record.state != AudioRecord.STATE_INITIALIZED) {
                throw RecorderError("麦克风初始化失败")
            }
            val out = ByteArrayOutputStream(capacity)
            val buffer = ByteArray(AudioConfig.BUFFER_BYTES)
            val limit = (maxSeconds * AudioConfig.SAMPLE_RATE).toInt()
            var samples = 0
            record.startRecording()
            try {
                while (samples < limit) {
                    val read = record.read(buffer, 0, buffer.size)
                    if (read <= 0) break
                    out.write(buffer, 0, read)
                    samples += read / AudioConfig.BYTES_PER_SAMPLE
                }
            } finally {
                record.stop()
            }
            return Pcm16Take(out.toByteArray(), AudioConfig.SAMPLE_RATE)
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