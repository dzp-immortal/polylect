package org.polylect.app

/**
 * The one audio configuration the app records with (PR20, T27).
 *
 * The contract is fixed: `VOICE_RECOGNITION` source, 48 kHz, mono, PCM16,
 * with AGC, noise suppression and echo cancellation explicitly off. Android
 * does not guarantee those three are off by default, and leaving them on
 * changes the pitch contour the engine measures.
 *
 * This is a plain data object so a JVM unit test can assert every field
 * without an emulator or a device.
 */
object AudioConfig {
    /** `MediaRecorder.AudioSource.VOICE_RECOGNITION`. */
    const val AUDIO_SOURCE: Int = 6

    /** Sample rate in Hz. */
    const val SAMPLE_RATE: Int = 48_000

    /** Mono. */
    const val CHANNEL_COUNT: Int = 1

    /** `AudioFormat.ENCODING_PCM_16BIT`. */
    const val ENCODING: Int = 2

    /** Bytes per sample for PCM16. */
    const val BYTES_PER_SAMPLE: Int = 2

    /** Automatic gain control must be off. */
    const val AGC: Boolean = false

    /** Noise suppression must be off. */
    const val NOISE_SUPPRESSOR: Boolean = false

    /** Echo cancellation must be off. */
    const val ECHO_CANCELLER: Boolean = false

    /** Longest single take, in seconds. */
    const val MAX_SECONDS: Int = 5

    /** Buffer size in bytes for one read. */
    const val BUFFER_BYTES: Int = SAMPLE_RATE / 10 * BYTES_PER_SAMPLE

    /** Expected duration for a loose syllable, in seconds. */
    const val LOOSE_SECONDS: Double = 1.0

    /** Expected duration for a checked syllable, in seconds. */
    const val CHECKED_SECONDS: Double = 0.5

    /** File name recordings would use, if they were ever persisted. */
    const val TAKE_FILE: String = "take.pcm"

    /** Total capacity in bytes for a maximum-length take. */
    fun capacityBytes(): Int = SAMPLE_RATE * MAX_SECONDS * BYTES_PER_SAMPLE

    /** Every setting the platform call needs, in one list for the test. */
    fun settings(): List<Pair<String, Any>> =
        listOf(
            "source" to AUDIO_SOURCE,
            "sampleRate" to SAMPLE_RATE,
            "channelCount" to CHANNEL_COUNT,
            "encoding" to ENCODING,
            "agc" to AGC,
            "noiseSuppressor" to NOISE_SUPPRESSOR,
            "echoCanceller" to ECHO_CANCELLER,
        )
}