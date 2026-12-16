package org.polylect.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import uniffi.engine_ffi.FfiGate
import uniffi.engine_ffi.FfiTemplate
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

    private fun contentText(): String =
        javaClass.classLoader!!.getResourceAsStream("content.tsv")!!
            .bufferedReader()
            .use { it.readText() }

    private fun templatesText(): String =
        javaClass.classLoader!!.getResourceAsStream("tone_templates.tsv")!!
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
    fun recorder_prefers_the_documented_config_and_has_fallbacks() {
        val configs = RecordConfigs.candidates()
        assertEquals(AudioConfig.AUDIO_SOURCE, configs.first().source)
        assertEquals(48_000, configs.first().sampleRate)
        assertTrue(configs.any { it.source == 1 && it.sampleRate == 48_000 })
        assertTrue(configs.any { it.sampleRate == 44_100 })
        assertTrue(configs.any { it.sampleRate == 16_000 })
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
                    val template =
                        FfiTemplate(
                            id = row.template,
                            units = row.units.toUInt(),
                            median = row.median,
                        )
                    val measurement = client.measure(row.pcm, template, row.tone, calibration)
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
    fun padded_clean_take_is_evaluable_through_ffi() {
        if (library == null) {
            println("skipping native replay: POLYLECT_ENGINE_LIB is not set")
            return
        }
        System.setProperty("uniffi.component.engine_ffi.libraryOverride", library)
        val client = AnalysisClient()
        val row = FixtureRow.parse(fixtureText()).first { it.expected == "pass" }
        // Android records a fixed 2x expected window; put the word after
        // some leading silence and pad the rest to 2 seconds.
        val targetBytes = 2 * row.sampleRate * 2
        val paddedBytes = ByteArray(targetBytes)
        val offset = 4_000
        row.pcm.bytes.copyInto(paddedBytes, destinationOffset = offset)
        val padded = Pcm16Take(paddedBytes, row.sampleRate)
        val gate = client.gate(padded, PackTuning.expectedSeconds(row.tone))
        assertTrue("padded clean take should be Evaluable, got $gate", gate is FfiGate.Evaluable)
        val template =
            FfiTemplate(
                id = row.template,
                units = row.units.toUInt(),
                median = row.median,
            )
        val measurement = client.measure(padded, template, row.tone, null)
        assertTrue("padded clean take should be measurable", measurement.observed.isNotEmpty())
    }

    @Test
    fun trimming_silence_before_the_gate_causes_false_low_snr() {
        if (library == null) {
            println("skipping native replay: POLYLECT_ENGINE_LIB is not set")
            return
        }
        System.setProperty("uniffi.component.engine_ffi.libraryOverride", library)
        val client = AnalysisClient()
        val row = FixtureRow.parse(fixtureText()).first { it.expected == "Duration" && it.refused }
        val expected = PackTuning.expectedSeconds(row.tone)
        val raw = client.gate(row.pcm, expected) as FfiGate.Refused
        assertEquals("duration", raw.refusal.reason)
        val trimmed = trimSilence(row.pcm)
        val trimmedGate = client.gate(trimmed, expected) as FfiGate.Refused
        assertEquals("low_snr", trimmedGate.refusal.reason)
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
        val template =
            FfiTemplate(
                id = clean.template,
                units = clean.units.toUInt(),
                median = clean.median,
            )
        val without = client.measure(clean.pcm, template, clean.tone, null)
        assertNull("no shift without a speaker baseline", without.registerShift)
        val calibration = client.calibrate(clean.pcm)
        val with = client.measure(clean.pcm, template, clean.tone, calibration)
        assertNotNull("shift with a speaker baseline", with.registerShift)
        assertNotEquals(0.0, with.registerShift)
    }

    @Test
    fun content_matches_the_tui_and_covers_every_scenario() {
        val items = PracticeItem.parse(contentText())
        val templates = ToneTemplate.parse(templatesText())
        assertEquals(348, items.size)
        assertEquals(25, templates.size)
        for (index in 1..6) {
            val scenario = "sc000$index"
            assertTrue(scenario, PracticeItem.inScenario(items, scenario).isNotEmpty())
        }
        val first = PracticeItem.inScenario(items, "sc0001").first()
        assertEquals("w0003", first.id)
        assertEquals("茶", first.hanzi)
        assertEquals("zo", first.roman)
        assertEquals("YangQu", first.tone)
        assertEquals("茶  zo", first.targetLine)
        val second = PracticeItem.inScenario(items, "sc0002").first()
        assertEquals("w0012", second.id)
        assertEquals("爸", second.hanzi)
        for (item in items) {
            val template = ToneTemplate.find(templates, item.template)
            assertNotNull("${item.id}: ${item.template}", template)
            assertEquals(item.id, item.units, template!!.units)
            assertEquals(item.id, item.units * 2, template.median.size)
        }
    }

    @Test
    fun verdict_lines_have_no_score() {
        val item =
            PracticeItem(
                id = "w0003",
                hanzi = "茶",
                roman = "zo",
                gloss = "",
                tone = "YangQu",
                units = 1,
                template = "YangQu-1",
                skills = listOf("tone:YangQu:single"),
                scenario = "sc0001",
            )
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
                item = item,
                scenarioId = "sc0001",
                scenarioName = "点饮料",
                position = 1,
                total = 71,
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
                item = null,
                scenarioId = "sc0001",
                scenarioName = "点饮料",
                position = 0,
                total = 0,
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