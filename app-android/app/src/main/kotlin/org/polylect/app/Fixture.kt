package org.polylect.app

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Locale

/**
 * One take decoded from PCM16 bytes (T27).
 *
 * The bytes arrive little-endian from `AudioRecord` and from the shared
 * fixture; this keeps them in that form so the FFI sees exactly the same
 * input on every platform.
 */
data class Pcm16Take(
    val bytes: ByteArray,
    val sampleRate: Int,
) {
    /** Number of 16-bit samples. */
    val sampleCount: Int
        get() = bytes.size / 2

    /** Duration in seconds. */
    val seconds: Double
        get() = sampleCount.toDouble() / sampleRate.toDouble()

    /** Decode to `Double` samples in `[-1, 1]` for display. */
    fun samples(): DoubleArray {
        val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        val out = DoubleArray(sampleCount)
        for (index in 0 until sampleCount) {
            out[index] = buffer.short.toDouble() / 32_767.0
        }
        return out
    }

    companion object {
        /** Decode a hex string from the shared fixture. */
        fun fromHex(hex: String, sampleRate: Int): Pcm16Take {
            val clean = hex.trim()
            require(clean.length % 2 == 0) { "hex length must be even" }
            val bytes = ByteArray(clean.length / 2)
            for (index in bytes.indices) {
                val slice = clean.substring(index * 2, index * 2 + 2)
                bytes[index] = slice.toInt(16).toByte()
            }
            return Pcm16Take(bytes, sampleRate)
        }
    }
}

/**
 * The shared take fixture: line-by-line parser (T27).
 *
 * `engine/tests/fixtures/takes.tsv` is the single source of truth for
 * "same PCM, same verdict". Android replays the bytes here; the JVM unit
 * test and the instrumented test read the same asset.
 */
data class FixtureRow(
    val id: String,
    val tone: String,
    val template: String,
    val units: Int,
    val median: List<Double>,
    val sampleRate: Int,
    val expected: String,
    val failure: Boolean,
    val refused: Boolean,
    val pcm: Pcm16Take,
) {
    companion object {
        /** Parse one TSV line, skipping the header. */
        fun parseLine(line: String): FixtureRow? {
            if (line.startsWith("id\t") || line.isBlank()) return null
            val columns = line.split('\t')
            if (columns.size != 10) return null
            return FixtureRow(
                id = columns[0],
                tone = columns[1],
                template = columns[2],
                units = columns[3].toInt(),
                median =
                    columns[4].split(',').map { value ->
                        value.toDouble()
                    },
                sampleRate = columns[5].toInt(),
                expected = columns[6],
                failure = columns[7] == "1",
                refused = columns[8] == "1",
                pcm = Pcm16Take.fromHex(columns[9], columns[5].toInt()),
            )
        }

        /** Parse a whole fixture text. */
        fun parse(text: String): List<FixtureRow> =
            text.lineSequence().mapNotNull { parseLine(it) }.toList()
    }
}

/**
 * The tuning the pack ships for the engine (T27).
 *
 * These are language data, not engine constants: tone durations, the
 * checked band and the two diagnosis thresholds all come from the pack.
 */
object PackTuning {
    /** Eight tone durations as `(name, duration, checked)`. */
    val TONES: List<Triple<String, Double, Boolean>> =
        listOf(
            Triple("YinPing", 1.0, false),
            Triple("YinQu", 1.0, false),
            Triple("YangQu", 1.0, false),
            Triple("YinShang", 1.0, false),
            Triple("YangPing", 1.0, false),
            Triple("YangShang", 1.0, false),
            Triple("YinRu", 0.5, true),
            Triple("YangRu", 0.5, true),
        )

    /** Contour distance above which the contour is wrong (PR22). */
    const val CONTOUR_THRESHOLD: Double = 2.0

    /** Register tolerance in semitones (PR22). */
    const val REGISTER_THRESHOLD: Double = 2.5

    /** Expected seconds for a tone: loose 1.0, checked 0.5. */
    fun expectedSeconds(tone: String): Double =
        if (tone == "YinRu" || tone == "YangRu") {
            AudioConfig.CHECKED_SECONDS
        } else {
            AudioConfig.LOOSE_SECONDS
        }

    /** Display name for a code returned by the engine. */
    fun learnerCode(code: String): String =
        when (code) {
            "ToneContourWrong" -> "声调走向"
            "ToneRegisterWrong" -> "调域高低"
            "ToneTimingWrong" -> "节奏"
            "EnteringMissing" -> "入声"
            "DurationWrong" -> "长短"
            "VoicingWrong" -> "清浊"
            "NotEvaluable" -> "这次不可评"
            else -> code
        }

    /** Format a duration with one decimal, locale-independent. */
    fun formatSeconds(seconds: Double): String = String.format(Locale.ROOT, "%.1f 秒", seconds)
}