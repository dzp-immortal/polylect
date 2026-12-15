package org.polylect.app

import kotlin.math.abs
import uniffi.engine_ffi.FfiCalibration
import uniffi.engine_ffi.FfiDimension
import uniffi.engine_ffi.FfiGate
import uniffi.engine_ffi.FfiMeasurement
import uniffi.engine_ffi.FfiTemplate
import uniffi.engine_ffi.FfiTone
import uniffi.engine_ffi.FfiVerdict
import uniffi.engine_ffi.calibrate
import uniffi.engine_ffi.contentVersion as engineContentVersion
import uniffi.engine_ffi.gate
import uniffi.engine_ffi.measure
import uniffi.engine_ffi.verdict

/**
 * One evaluated take, in learner-facing form (T27).
 */
data class TakeOutcome(
    val code: String,
    val evaluated: Boolean,
    val clean: Boolean,
    val seconds: Double,
    val observed: List<Double>,
    val registerShift: Double?,
) {
    /** Whether this attempt should count as a failure. */
    val failure: Boolean
        get() = evaluated && !clean

    /** Learner-facing label. */
    val label: String
        get() = if (clean) "这一条通过" else PackTuning.learnerCode(code)
}

/**
 * The Android analysis client (T27).
 *
 * It owns no measurement logic: every number comes from the engine via
 * UniFFI. This class only maps the Kotlin data into the FFI records and
 * back, and applies the pack's thresholds to build dimensions — exactly
 * what the TUI does in Rust.
 */
class AnalysisClient {
    /** Content version the app must show with every attempt (PR21). */
    fun contentVersion(): String = engineContentVersion()

    /** Calibrate a speaker from one clean take. */
    fun calibrate(take: Pcm16Take): FfiCalibration =
        calibrate(take.bytes, take.sampleRate.toUInt())

    /** Run the four-threshold gate. */
    fun gate(take: Pcm16Take, expectedSeconds: Double): FfiGate =
        gate(take.bytes, take.sampleRate.toUInt(), expectedSeconds)

    /** Measure one take against one practice item and its tone template. */
    fun measure(
        take: Pcm16Take,
        item: PracticeItem,
        template: ToneTemplate,
        calibration: FfiCalibration?,
    ): FfiMeasurement =
        measure(
            take,
            FfiTemplate(
                id = item.template,
                units = template.units.toUInt(),
                median = template.median,
            ),
            item.tone,
            calibration,
        )

    /** Measure one take against one template. */
    fun measure(
        take: Pcm16Take,
        template: FfiTemplate,
        tone: String,
        calibration: FfiCalibration?,
    ): FfiMeasurement =
        measure(
            take.bytes,
            take.sampleRate.toUInt(),
            template,
            tone,
            PackTuning.TONES.map { (name, duration, checked) ->
                FfiTone(name = name, duration = duration, checked = checked)
            },
            calibration,
        )

    /** Build dimensions the way the TUI does, then aggregate them. */
    fun verdict(measurement: FfiMeasurement): FfiVerdict {
        val dimensions =
            mutableListOf(
                FfiDimension(
                    name = "contour",
                    score = contourScore(measurement.distance),
                    diagnosis = "ToneContourWrong",
                ),
            )
        measurement.registerShift?.let { shift ->
            dimensions +=
                FfiDimension(
                    name = "register",
                    score = registerScore(shift),
                    diagnosis = "ToneRegisterWrong",
                )
        }
        dimensions +=
            FfiDimension(
                name = "duration",
                score = if (measurement.durationWrong == true) 0.5 else 1.0,
                diagnosis = "DurationWrong",
            )
        return verdict(dimensions)
    }

    /** Whether the aggregate triggered nothing. */
    fun isClean(verdict: FfiVerdict, measurement: FfiMeasurement): Boolean =
        verdict.evaluated && verdict.weakest == null && measurement.durationWrong != true

    /** Score one take, or return `null` when the gate refuses it. */
    fun analyse(
        take: Pcm16Take,
        item: PracticeItem,
        template: ToneTemplate,
        calibration: FfiCalibration?,
    ): TakeOutcome? {
        val expected = PackTuning.expectedSeconds(item.tone)
        return when (val gate = gate(take, expected)) {
            is FfiGate.Refused -> null
            is FfiGate.Evaluable -> {
                val measurement = measure(take, item, template, calibration)
                val verdict = verdict(measurement)
                TakeOutcome(
                    code = verdict.primary,
                    evaluated = verdict.evaluated,
                    clean = isClean(verdict, measurement),
                    seconds = take.seconds,
                    observed = measurement.observed,
                    registerShift = measurement.registerShift,
                )
            }
        }
    }

    private fun contourScore(distance: Double): Double =
        if (distance <= PackTuning.CONTOUR_THRESHOLD) {
            1.0
        } else {
            minOf(PackTuning.CONTOUR_THRESHOLD / distance.coerceAtLeast(1e-9), 1.0)
        }

    private fun registerScore(shift: Double): Double =
        if (abs(shift) <= PackTuning.REGISTER_THRESHOLD) {
            1.0
        } else {
            minOf(PackTuning.REGISTER_THRESHOLD / abs(shift).coerceAtLeast(1e-9), 1.0)
        }
}