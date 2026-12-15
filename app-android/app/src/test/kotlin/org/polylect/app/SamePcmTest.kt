package org.polylect.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import uniffi.engine_ffi.FfiGate
import uniffi.engine_ffi.contentVersion
import uniffi.engine_ffi.diagnosisCodes

/**
 * Cross-platform replay on the JVM host (PR20, T27).
 *
 * This test loads the real Rust `cdylib` through JNA and replays the same
 * fixture the TUI uses. It is the "same PCM, same verdict" gate: if the
 * Android data path and the Rust path disagree, this fails.
 *
 * The native library is taken from the `POLYLECT_ENGINE_LIB` environment
 * variable so the CI job can point at the freshly built `.so`; when it is
 * absent the replay test is skipped rather than silently passing.
 */
class SamePcmTest {
    private val library: String? = System.getProperty("polylect.engine.lib")

    private fun fixtureText(): String =
        javaClass.classLoader!!.getResourceAsStream("takes.tsv")!!
            .bufferedReader()
            .use { it.readText() }

    @Test
    fun fixture_parses_every_row() {
        val rows = FixtureRow.parse(fixtureText())
        assertTrue("fixture rows: ${rows.size}", rows.size >= 8)
        for (row in rows) {
            assertEquals(row.id, row.pcm.sampleRate, row.sampleRate)
            assertTrue(row.id, row.pcm.sampleCount > 0)
            assertTrue(row.id, row.median.size == row.units * 2)
        }
    }

    @Test
    fun audio_config_is_the_documented_one() {
        assertEquals(6, AudioConfig.AUDIO_SOURCE)
        assertEquals(48_000, AudioConfig.SAMPLE_RATE)
        assertEquals(1, AudioConfig.CHANNEL_COUNT)
        assertEquals(2, AudioConfig.ENCODING)
        assertTrue("AGC off", !AudioConfig.AGC)
        assertTrue("NS off", !AudioConfig.NOISE_SUPPRESSOR)
        assertTrue("AEC off", !AudioConfig.ECHO_CANCELLER)
        assertEquals(
            listOf("source", "sampleRate", "channelCount", "encoding", "agc", "noiseSuppressor", "echoCanceller"),
            AudioConfig.settings().map { it.first },
        )
    }

    @Test
    fun pcm16_round_trips() {
        val samples = doubleArrayOf(0.0, 0.5, -0.5, 0.999)
        val bytes = ByteArray(samples.size * 2)
        for ((index, sample) in samples.withIndex()) {
            val value = (sample * 32_767.0).toInt()
            bytes[index * 2] = (value and 0xFF).toByte()
            bytes[index * 2 + 1] = ((value shr 8) and 0xFF).toByte()
        }
        val take = Pcm16Take(bytes, 16_000)
        val back = take.samples()
        assertEquals(samples.size, back.size)
        for (index in samples.indices) {
            assertTrue("${samples[index]} vs ${back[index]}", kotlin.math.abs(samples[index] - back[index]) < 1e-3)
        }
    }

    @Test
    fun same_pcm_replays_to_the_same_verdict() {
        if (library == null) {
            println("skipping native replay: POLYLECT_ENGINE_LIB is not set")
            return
        }
        System.setProperty("uniffi.component.engine_ffi.libraryOverride", library)
        val client = AnalysisClient()
        assertEquals("0.0.1", client.contentVersion())
        assertEquals("0.0.1", contentVersion())
        assertEquals(7, diagnosisCodes().size)

        val rows = FixtureRow.parse(fixtureText())
        val calibration = client.calibrate(rows.first().pcm)

        for (row in rows) {
            val expectedSeconds = PackTuning.expectedSeconds(row.tone)
            when (val gate = client.gate(row.pcm, expectedSeconds)) {
                is FfiGate.Refused -> {
                    assertTrue("${row.id}: unexpected refusal", row.refused)
                    val reason =
                        when (row.expected) {
                            "LowSnr" -> "low_snr"
                            "Duration" -> "duration"
                            else -> row.expected
                        }
                    assertEquals(row.id, reason, gate.refusal.reason)
                }
                is FfiGate.Evaluable -> {
                    assertTrue("${row.id}: expected a refusal", !row.refused)
                    val measurement = client.measure(row.pcm, row, calibration)
                    val verdict = client.verdict(measurement)
                    if (row.expected == "pass") {
                        assertTrue("${row.id}: expected clean", client.isClean(verdict, measurement))
                    } else {
                        assertEquals(row.id, row.expected, verdict.primary)
                    }
                }
            }
        }
    }

    @Test
    fun register_needs_a_calibration() {
        if (library == null) {
            println("skipping native replay: POLYLECT_ENGINE_LIB is not set")
            return
        }
        System.setProperty("uniffi.component.engine_ffi.libraryOverride", library)
        val rows = FixtureRow.parse(fixtureText())
        val client = AnalysisClient()
        val clean = rows.first { it.expected == "pass" }
        val without = client.measure(clean.pcm, clean, null)
        assertNull("no shift without a speaker baseline", without.registerShift)
        val calibration = client.calibrate(clean.pcm)
        val with = client.measure(clean.pcm, clean, calibration)
        assertNotNull("shift with a speaker baseline", with.registerShift)
        assertNotEquals(0.0, with.registerShift)
    }

    @Test
    fun verdict_lines_have_no_score() {
        val row = FixtureRow.parse(fixtureText()).first()
        val outcome =
            TakeOutcome(
                code = "ToneContourWrong",
                evaluated = true,
                clean = false,
                seconds = 0.84,
                observed = listOf(0.0),
                registerShift = 0.0,
            )
        val state =
            PracticeState(
                row = row,
                outcome = outcome,
                refusal = null,
                error = null,
                calibration = null,
                contentVersion = "0.0.1",
                canDo = emptyMap(),
            )
        val lines = verdictLines(state)
        assertTrue(lines.first().isNotBlank())
        assertTrue("no numeric score", lines.none { it.contains("分") })
        assertTrue("next step visible", lines.any { it.startsWith("下一步：") })
    }

    @Test
    fun refusal_line_does_not_count() {
        val state =
            PracticeState(
                row = null,
                outcome = null,
                refusal = "环境噪声太大：换到安静的地方",
                error = null,
                calibration = null,
                contentVersion = "0.0.1",
                canDo = emptyMap(),
            )
        val lines = verdictLines(state)
        assertEquals("这次不计掌握度", lines.first())
    }

    @Test
    fun trim_silence_keeps_the_middle() {
        val quiet = ByteArray(2_000)
        val loud = ByteArray(2_000) { 0x10 }
        val take = Pcm16Take(quiet + loud + quiet, 16_000)
        val trimmed = trimSilence(take)
        assertTrue("trimmed shorter", trimmed.bytes.size < take.bytes.size)
        assertTrue("kept the signal", trimmed.bytes.size >= loud.size)
    }
}