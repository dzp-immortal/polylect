package org.polylect.app

import uniffi.engine_ffi.FfiCalibration
import uniffi.engine_ffi.FfiGate

/**
 * Record and analyse one lesson activity using the existing Recorder and
 * AnalysisClient (T35 / PR26). No new audio path or network is added.
 */
fun takeLessonAudio(
    item: PracticeItem,
    template: ToneTemplate,
    recorder: Recorder,
    client: AnalysisClient,
    calibration: FfiCalibration?,
    onCalibrated: (FfiCalibration) -> Unit = {},
): LessonTake {
    return try {
        val expected = PackTuning.expectedSeconds(item.tone)
        val maxSeconds = maxOf(expected * 2.0, 1.0)
        val take = recorder.record(maxSeconds)
        when (val gate = client.gate(take, expected)) {
            is FfiGate.Refused -> LessonTake.Refused(gate.refusal.line)
            is FfiGate.Evaluable -> {
                var effectiveCalibration = calibration
                if (effectiveCalibration == null) {
                    effectiveCalibration =
                        runCatching { client.calibrate(take) }.getOrNull()
                    if (effectiveCalibration != null) {
                        onCalibrated(effectiveCalibration)
                    }
                }
                val outcome = client.analyse(take, item, template, effectiveCalibration)
                if (outcome == null) {
                    LessonTake.Refused("这次不可评")
                } else {
                    LessonTake.Evaluated(outcome)
                }
            }
        }
    } catch (failure: RecorderError) {
        LessonTake.Error(failure.reason)
    } catch (failure: Exception) {
        LessonTake.Error("分析失败：" + (failure.message ?: failure.javaClass.simpleName))
    }
}
