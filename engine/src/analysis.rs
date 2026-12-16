//! Shared take-analysis pipeline: gate, measurement and dimensions.
//!
//! The TUI and the Android client must produce the same verdict from the
//! same PCM (PR20). To make that structurally true, both call this
//! module; neither re-implements frame energy, calibration or the
//! dimension thresholds. The engine stays language-agnostic: the caller
//! passes the template, the tone label and the duration model in.
//!
//! This is the *app-facing* pipeline, not a new measurement algorithm.
//! It wires the existing pieces in the one order the contract allows:
//!
//! `refusal gate → F0 → calibration → normalisation → resample →
//!  DTW distance + point diagnosis → duration → dimensions`

use crate::measurement::f0::{estimate, PitchTrack, FRAME_MS};
use crate::measurement::normalize::{calibrate, normalise, resample, Calibration};
use crate::measurement::refusal::{gate, snr_db, Refusal, SignalStats, Verdict};
use crate::scoring::diagnose::{DiagnosisCode, Dimension};
use crate::scoring::distance::{dtw_distance, point_diagnosis, PointDiagnosis};
use crate::scoring::duration::{
    DurationModel, DURATION_TOLERANCE, ENTERING_MAX_RATIO, ENTERING_MIN_RATIO,
};

/// One template's median curve in semitones, `2 * units`.
#[derive(Debug, Clone, PartialEq)]
pub struct Template {
    /// Stable id, e.g. `YinPing-2`.
    pub id: String,
    /// Syllable count.
    pub units: usize,
    /// Median curve, `2 * units` points.
    pub median: Vec<f64>,
}

/// A mono PCM take.
#[derive(Debug, Clone, PartialEq)]
pub struct Take {
    /// Samples in `[-1, 1]`.
    pub samples: Vec<f32>,
    /// Sample rate in Hz.
    pub sample_rate: u32,
}

/// Everything the verdict needs from a take.
#[derive(Debug, Clone, PartialEq)]
pub struct Measurement {
    /// Normalised pitch curve, `2 * units`.
    pub observed: Vec<f64>,
    /// DTW distance to the template.
    pub distance: f64,
    /// Per-syllable deviation.
    pub points: Vec<PointDiagnosis>,
    /// Duration verdict when the tone model knows the tone.
    pub duration_wrong: Option<bool>,
    /// Coverage of the pitch track as a share of the take.
    pub voiced_ratio: f64,
    /// Speaker-relative register shift in semitones, `None` when no
    /// speaker calibration was supplied (the dimension is then not
    /// evaluated rather than faked).
    pub register_shift: Option<f64>,
}

/// Why a take could not be measured.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MeasureError {
    /// The engine could not extract pitch.
    NoPitch,
    /// The curve could not be normalised.
    NoVoiced,
    /// The template is missing or malformed.
    BadTemplate(String),
}

/// Thresholds for the local diagnosis (PR22 hypothesis values).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Thresholds {
    /// DTW contour distance above which the contour is wrong.
    pub contour: f64,
    /// Mean absolute deviation in semitones above which the register is wrong.
    pub register: f64,
}

impl Default for Thresholds {
    fn default() -> Self {
        Self {
            contour: 2.0,
            register: 2.5,
        }
    }
}

/// Signal quality gate before diagnosis.
///
/// `frame_energies` are computed here, not by the caller, so the TUI
/// and Android cannot drift on frame length or silence handling.
#[must_use]
pub fn quality_gate(take: &Take, track: Option<&PitchTrack>, expected_s: f64) -> Verdict {
    let frame_energies: Vec<f64> = take
        .samples
        .chunks(480)
        .map(|chunk| {
            let sum: f64 = chunk.iter().map(|sample| f64::from(*sample).powi(2)).sum();
            sum / chunk.len().max(1) as f64
        })
        .collect();
    let snr = snr_db(&frame_energies).unwrap_or(0.0);
    let voiced = track.map_or(0.0, |track| track.voiced_ratio);
    let clipped = take
        .samples
        .iter()
        .filter(|sample| sample.abs() >= 0.999)
        .count();
    let clipping = clipped as f64 / take.samples.len().max(1) as f64;
    let duration = track.map_or_else(
        || take.samples.len() as f64 / f64::from(take.sample_rate),
        voiced_seconds,
    );
    gate(SignalStats {
        snr_db: snr,
        voiced_ratio: voiced,
        clipping_ratio: clipping,
        duration_s: duration,
        expected_s,
    })
}

/// Measure a take against the template.
///
/// # Errors
///
/// Returns [`MeasureError`] when pitch cannot be extracted, the curve is
/// empty or the template does not match the syllable count.
pub fn measure(
    take: &Take,
    template: &Template,
    model: &DurationModel,
    tone5: &str,
    calibration: Option<&Calibration>,
) -> Result<Measurement, MeasureError> {
    let track = estimate(&take.samples, take.sample_rate)
        .ok()
        .flatten()
        .ok_or(MeasureError::NoPitch)?;
    // Register is a speaker property (PR8). Calibrating each take on
    // itself would cancel exactly the shift the register dimension is
    // meant to see, so the caller supplies the speaker calibration; when
    // it does not, register is reported as not evaluated.
    let effective = match calibration {
        Some(fixed) => *fixed,
        None => calibrate(&track).map_err(|_| MeasureError::NoVoiced)?,
    };
    let normalised = normalise(&track, &effective).map_err(|_| MeasureError::NoVoiced)?;
    let observed = resample(&normalised, template.units).map_err(|_| MeasureError::NoVoiced)?;
    if observed.len() != template.median.len() {
        return Err(MeasureError::BadTemplate(template.id.clone()));
    }
    // Contour is shape, not level: a pure register shift must not be
    // reported as a contour error too (PR11 rows 4-5). Both curves are
    // centred on their own mean before the DTW comparison, so the
    // distance is level-invariant; direction/magnitude in `points` stay
    // absolute for the "higher/lower" display.
    let centred_observed = centre(&observed);
    let centred_target = centre(&template.median);
    let distance = dtw_distance(&centred_observed, &centred_target)
        .map_err(|_| MeasureError::BadTemplate(template.id.clone()))?;
    let points = point_diagnosis(&observed, &template.median, template.units)
        .map_err(|_| MeasureError::BadTemplate(template.id.clone()))?;
    let seconds = voiced_seconds(&track);
    let duration_wrong = model
        .classify(tone5, seconds)
        .ok()
        .map(|verdict| duration_is_wrong(verdict.ratio, model.is_checked(tone5)));
    // Register is the whole utterance sitting above or below where the
    // template says it should, once the speaker's own median is removed.
    // Comparing medians directly would read any high-pitch tone (a
    // falling contour starts high) as a register error.
    let register_shift = match calibration {
        Some(fixed) => {
            // The observed curve is speaker-relative already.
            let _ = fixed;
            Some(mean(&observed) - mean(&template.median))
        }
        None => None,
    };
    Ok(Measurement {
        observed,
        distance,
        points,
        duration_wrong,
        voiced_ratio: track.voiced_ratio,
        register_shift,
    })
}

/// Mean of a curve.
fn mean(curve: &[f64]) -> f64 {
    if curve.is_empty() {
        return 0.0;
    }
    curve.iter().sum::<f64>() / curve.len() as f64
}

/// Subtract the curve's mean so comparisons are level-invariant.
fn centre(curve: &[f64]) -> Vec<f64> {
    if curve.is_empty() {
        return Vec::new();
    }
    let mean = curve.iter().sum::<f64>() / curve.len() as f64;
    curve.iter().map(|value| value - mean).collect()
}

impl Take {
    /// Encode as 16-bit mono little-endian PCM (what Android records).
    #[must_use]
    pub fn to_pcm16(&self) -> Vec<u8> {
        let mut out = Vec::with_capacity(self.samples.len() * 2);
        for sample in &self.samples {
            let value = (sample.clamp(-1.0, 1.0) * 32_767.0).round() as i16;
            out.extend_from_slice(&value.to_le_bytes());
        }
        out
    }
}

/// Decode 16-bit mono little-endian PCM.
///
/// Returns `None` when the byte count is not even.
#[must_use]
pub fn take_from_pcm16(bytes: &[u8], sample_rate: u32) -> Option<Take> {
    if bytes.len() % 2 != 0 {
        return None;
    }
    let samples = bytes
        .chunks_exact(2)
        .map(|pair| {
            let value = i16::from_le_bytes([pair[0], pair[1]]);
            f32::from(value) / 32_767.0
        })
        .collect();
    Some(Take {
        samples,
        sample_rate,
    })
}

/// Calibrate a speaker from one clean take (PR8).
///
/// # Errors
///
/// Returns [`MeasureError::NoPitch`] when the take has no usable pitch.
pub fn calibrate_take(take: &Take) -> Result<Calibration, MeasureError> {
    let track = estimate(&take.samples, take.sample_rate)
        .ok()
        .flatten()
        .ok_or(MeasureError::NoPitch)?;
    calibrate(&track).map_err(|_| MeasureError::NoVoiced)
}

/// Duration of the voiced span, in seconds.
///
/// The recording length includes leading and trailing silence, so it
/// cannot be compared with the expected syllable duration. The span from
/// the first to the last voiced frame is the utterance.
fn voiced_seconds(track: &PitchTrack) -> f64 {
    let mut first: Option<f64> = None;
    let mut last: Option<f64> = None;
    for frame in &track.frames {
        if frame.hz.is_some() {
            first.get_or_insert(frame.time_ms);
            last = Some(frame.time_ms);
        }
    }
    match (first, last) {
        // The span from the first to the last voiced frame. Frames
        // overlap (25 ms window, 10 ms hop), so summing per-frame time
        // would over-count by 2.5x.
        (Some(first), Some(last)) => ((last - first).max(0.0) + FRAME_MS) / 1000.0,
        _ => 0.0,
    }
}

/// Whether a duration ratio is wrong for this tone class.
///
/// Checked tones use the 0.40-0.60 band from the decision table
/// (`23-diagnosis-remediation.md` section 4); loose tones use the
/// generic tolerance. Using the generic band for checked tones would
/// make `DurationWrong` unreachable, because the refusal gate already
/// rejects anything beyond 2.5x.
fn duration_is_wrong(ratio: f64, checked: bool) -> bool {
    if checked {
        !(ENTERING_MIN_RATIO..=ENTERING_MAX_RATIO).contains(&ratio)
    } else {
        ratio > DURATION_TOLERANCE || ratio < 1.0 / DURATION_TOLERANCE
    }
}

/// Turn a measurement into the engine's dimension list.
///
/// The thresholds are the PR22 hypothesis values; the caller passes them
/// in so a future calibration task can change them in one place.
#[must_use]
pub fn dimensions(measurement: &Measurement, thresholds: Thresholds) -> Vec<Dimension> {
    let contour_ok = measurement.distance <= thresholds.contour;
    // Register uses the speaker-relative shift, not the point curve
    // (averaging point deviations would just repeat contour). Without a
    // speaker calibration the dimension is not evaluated.
    let register_score = measurement.register_shift.map(|shift| {
        if shift.abs() <= thresholds.register {
            1.0
        } else {
            (thresholds.register / shift.abs().max(1e-9)).min(1.0)
        }
    });
    let mut out = vec![Dimension {
        name: "contour",
        score: Some(if contour_ok {
            1.0
        } else {
            (thresholds.contour / measurement.distance.max(1e-9)).min(1.0)
        }),
        diagnosis: DiagnosisCode::ToneContourWrong,
    }];
    // A dimension that was not measured is absent, not failed: claiming
    // "register wrong" without a speaker baseline would be a guess.
    if let Some(score) = register_score {
        out.push(Dimension {
            name: "register",
            score: Some(score),
            diagnosis: DiagnosisCode::ToneRegisterWrong,
        });
    }
    out.push(match measurement.duration_wrong {
        Some(true) => Dimension {
            name: "duration",
            score: Some(0.5),
            diagnosis: DiagnosisCode::DurationWrong,
        },
        _ => Dimension {
            name: "duration",
            score: Some(1.0),
            diagnosis: DiagnosisCode::DurationWrong,
        },
    });
    out
}

/// The refusal for a take, with the learner-facing line.
#[must_use]
pub fn refusal_line(refusal: &Refusal) -> String {
    format!(
        "{}：{}",
        refusal.reason.label(),
        refusal.reason.suggestion()
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn take(samples: Vec<f32>, rate: u32) -> Take {
        Take {
            samples,
            sample_rate: rate,
        }
    }

    #[test]
    fn session_take_default_thresholds_match_pr22() {
        let thresholds = Thresholds::default();
        assert!((thresholds.contour - 2.0).abs() < f64::EPSILON);
        assert!((thresholds.register - 2.5).abs() < f64::EPSILON);
    }

    #[test]
    fn session_take_silence_is_refused() {
        let silence = take(vec![0.0; 16_000], 16_000);
        assert!(matches!(
            quality_gate(&silence, None, 1.0),
            Verdict::Refused(_)
        ));
    }

    #[test]
    fn session_take_refusal_line_is_learner_facing() {
        let silence = take(vec![0.0; 16_000], 16_000);
        match quality_gate(&silence, None, 1.0) {
            Verdict::Refused(refusal) => {
                let line = refusal_line(&refusal);
                assert!(line.contains('：'));
                assert!(!line.contains("snr"));
            }
            Verdict::Evaluable => panic!("silence must be refused"),
        }
    }

    fn model() -> DurationModel {
        let mut per_tone = std::collections::BTreeMap::new();
        for tone in [
            "YinPing",
            "YinQu",
            "YangQu",
            "YinRu",
            "YangRu",
            "YinShang",
            "YangPing",
            "YangShang",
        ] {
            let checked = matches!(tone, "YinRu" | "YangRu");
            per_tone.insert(tone.to_owned(), if checked { 0.5 } else { 1.0 });
        }
        crate::scoring::duration::from_inventory(
            &per_tone,
            &["YinRu".to_owned(), "YangRu".to_owned()],
        )
        .expect("model")
    }

    /// Render a whistle, repeat/trim to `seconds`, pad with silence.
    fn synth(curve: &[f64], seconds: f64) -> Take {
        let units = curve.len() / 2;
        let whistle =
            crate::measurement::whistle::render(curve, units, 16_000, 200.0).expect("whistle");
        let want = (seconds * 16_000.0) as usize;
        let mut samples = vec![0.0_f32; 4_800];
        let mut filled = 0;
        while filled < want {
            let take = (want - filled).min(whistle.samples.len());
            samples.extend_from_slice(&whistle.samples[..take]);
            filled += take;
        }
        samples.extend(std::iter::repeat_n(0.0_f32, 4_800));
        take(samples, 16_000)
    }

    fn fixture_template() -> Template {
        Template {
            id: "flat-2".to_owned(),
            units: 2,
            median: vec![0.0, 0.0, 0.0, 0.0],
        }
    }

    #[test]
    fn session_take_silence_padding_does_not_refuse_clean_speech() {
        // Android/TUI record a fixed maximum length (2x expected) and keep
        // leading/trailing silence raw. A 0.84 s syllable in a 2 s take is
        // still a clean take; SNR and voiced ratio must not treat the
        // padding as failure.
        let mut padded = synth(&[0.0, 0.0, 0.0, 0.0], 0.84);
        padded.samples.resize(32_000, 0.0);
        let track = estimate(&padded.samples, padded.sample_rate).ok().flatten();
        assert!(
            matches!(
                quality_gate(&padded, track.as_ref(), 1.0),
                Verdict::Evaluable
            ),
            "padded clean take must be evaluable, got {:?}",
            quality_gate(&padded, track.as_ref(), 1.0)
        );
        let measurement =
            measure(&padded, &fixture_template(), &model(), "YinPing", None).expect("measure");
        assert!(measurement.distance.is_finite());
    }

    #[test]
    fn session_take_quiet_normal_voice_remains_evaluable() {
        // Quiet normal phonation is just a smaller clean signal; the
        // gate must not confuse low amplitude with whisper (no voicing).
        let mut quiet = synth(&[0.0, 0.0, 0.0, 0.0], 0.84);
        for sample in &mut quiet.samples {
            *sample *= 0.01;
        }
        let track = estimate(&quiet.samples, quiet.sample_rate).ok().flatten();
        assert!(
            matches!(
                quality_gate(&quiet, track.as_ref(), 1.0),
                Verdict::Evaluable
            ),
            "quiet normal voice must remain evaluable: {:?}",
            quality_gate(&quiet, track.as_ref(), 1.0)
        );
    }

    #[test]
    fn session_take_short_clean_word_in_long_take_is_evaluable() {
        // Even a short 0.5 s word inside a 2 s take must be judged on the
        // speech span, not on the empty padding around it.
        let mut padded = synth(&[0.0, 0.0, 0.0, 0.0], 0.5);
        padded.samples.resize(32_000, 0.0);
        let track = estimate(&padded.samples, padded.sample_rate).ok().flatten();
        assert!(
            matches!(
                quality_gate(&padded, track.as_ref(), 1.0),
                Verdict::Evaluable
            ),
            "short clean word must be evaluable, got {:?}",
            quality_gate(&padded, track.as_ref(), 1.0)
        );
    }

    #[test]
    fn session_take_a_clean_take_triggers_nothing() {
        // A "pass" is a dimension scoring exactly 1.0. Scoring it 0.9
        // used to make every take a failure and push every learner into
        // the needs-human branch after three attempts.
        let take = synth(&[0.0, 0.0, 0.0, 0.0], 0.84);
        let measurement =
            measure(&take, &fixture_template(), &model(), "YinPing", None).expect("measure");
        let dims = dimensions(&measurement, Thresholds::default());
        for dim in &dims {
            assert_eq!(dim.score, Some(1.0), "{}", dim.name);
        }
    }

    #[test]
    fn session_take_checked_duration_uses_its_own_band() {
        // A 0.60 s take against a 0.5 s expectation is ratio 1.2: well
        // inside the 2.5x gate, but outside the 0.40-0.60 checked band.
        // It must still be DurationWrong (D71).
        let curve = [3.0, 4.0];
        let take = synth(&curve, 0.60);
        let template = Template {
            id: "YinRu-1".to_owned(),
            units: 1,
            median: curve.to_vec(),
        };
        let measurement = measure(&take, &template, &model(), "YinRu", None).expect("measure");
        assert_eq!(measurement.duration_wrong, Some(true));
    }

    #[test]
    fn session_take_register_needs_a_speaker_baseline() {
        // Without a speaker calibration the register dimension must be
        // absent, not guessed from the take itself (which would cancel
        // the shift it is supposed to see).
        let curve = [7.0, 7.0, 7.0, 7.0];
        let take = synth(&curve, 0.84);
        let measurement =
            measure(&take, &fixture_template(), &model(), "YinPing", None).expect("measure");
        assert_eq!(measurement.register_shift, None);
        let dims = dimensions(&measurement, Thresholds::default());
        assert!(dims.iter().all(|dim| dim.name != "register"));
    }

    #[test]
    fn session_take_register_reads_the_speaker_shift() {
        let baseline = synth(&[0.0, 0.0, 0.0, 0.0], 0.84);
        let calibration = calibrate_take(&baseline).expect("calibration");
        let take = synth(&[7.0, 7.0, 7.0, 7.0], 0.84);
        let measurement = measure(
            &take,
            &fixture_template(),
            &model(),
            "YinPing",
            Some(&calibration),
        )
        .expect("measure");
        let shift = measurement.register_shift.expect("shift");
        assert!(shift > 6.0 && shift < 8.0, "shift {shift}");
        let dims = dimensions(&measurement, Thresholds::default());
        let register = dims
            .iter()
            .find(|dim| dim.name == "register")
            .expect("register dimension");
        assert!(register.score.is_some_and(|score| score < 1.0));
    }

    #[test]
    fn session_take_missing_pitch_is_an_error() {
        let whisper = take(vec![0.0; 1000], 16_000);
        let template = Template {
            id: "YinPing-1".to_owned(),
            units: 1,
            median: vec![0.0, 1.0],
        };
        let model = {
            let mut per_tone = std::collections::BTreeMap::new();
            for tone in [
                "YinPing",
                "YinQu",
                "YangQu",
                "YinRu",
                "YangRu",
                "YinShang",
                "YangPing",
                "YangShang",
            ] {
                let checked = matches!(tone, "YinRu" | "YangRu");
                per_tone.insert(tone.to_owned(), if checked { 0.5 } else { 1.0 });
            }
            crate::scoring::duration::from_inventory(
                &per_tone,
                &["YinRu".to_owned(), "YangRu".to_owned()],
            )
            .expect("model")
        };
        assert_eq!(
            measure(&whisper, &template, &model, "YinPing", None),
            Err(MeasureError::NoPitch)
        );
    }
}
