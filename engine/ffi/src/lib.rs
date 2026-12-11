//! `UniFFI` surface for the polylect engine (T26).
//!
//! Seven calls, no logic: every one delegates to `engine`. The reason for
//! keeping this a separate crate is licence layering (HC-8): `engine/` is
//! Apache-2.0, and the binding generator is MPL-2.0, which must not leak
//! into the core.
//!
//! The audio contract is 16-bit mono PCM, because Android `AudioRecord`
//! returns exactly that (`VOICE_RECOGNITION`, mono, PCM16, PR20). The
//! TUI converts its f32 capture the same way, so a fixture replayed on
//! either platform reaches the same verdict.
//!
//! Nothing here knows a language (HC-10): tone names, templates and the
//! duration model all arrive as caller data.

#![forbid(unsafe_code)]
// `UniFFI` passes owned values across the boundary by design; taking
// references would not generate the same Kotlin surface.
#![allow(clippy::needless_pass_by_value)]

use std::collections::BTreeMap;

use engine::analysis::{
    calibrate_take, measure as analyse, quality_gate, take_from_pcm16,
    Measurement as CoreMeasurement, Take, Template,
};
use engine::measurement::normalize::Calibration;
use engine::measurement::refusal::{RefusalReason, Verdict};
use engine::scoring::diagnose::{aggregate, DiagnosisCode, Dimension};
use engine::scoring::distance::PointDiagnosis;
use engine::scoring::duration::{from_inventory, DurationModel};

uniffi::setup_scaffolding!();

/// Errors crossing the FFI boundary.
#[derive(Debug, thiserror::Error, uniffi::Error)]
pub enum FfiError {
    /// The PCM byte count is not a whole number of samples.
    #[error("PCM byte count must be even")]
    OddPcmLength,
    /// Pitch could not be extracted from the take.
    #[error("no pitch in the take")]
    NoPitch,
    /// The take had no voiced frame to calibrate on.
    #[error("no voiced frames")]
    NoVoiced,
    /// The template does not match the take.
    #[error("template {id} does not match the take")]
    BadTemplate {
        /// The template id that failed.
        id: String,
    },
    /// The duration model was rejected by the core.
    #[error("bad duration model: {reason}")]
    BadDurationModel {
        /// Human-readable reason from the core.
        reason: String,
    },
    /// A dimension name the core does not know.
    #[error("unknown dimension: {name}")]
    UnknownDimension {
        /// The name the caller sent.
        name: String,
    },
    /// A diagnosis code the core does not know.
    #[error("unknown diagnosis code: {name}")]
    UnknownCode {
        /// The code the caller sent.
        name: String,
    },
}

impl From<engine::analysis::MeasureError> for FfiError {
    fn from(error: engine::analysis::MeasureError) -> Self {
        match error {
            engine::analysis::MeasureError::NoPitch => Self::NoPitch,
            engine::analysis::MeasureError::NoVoiced => Self::NoVoiced,
            engine::analysis::MeasureError::BadTemplate(id) => Self::BadTemplate { id },
        }
    }
}

/// One tone template, `2 * units` median points in semitones.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiTemplate {
    /// Stable id, e.g. `YinPing-2`.
    pub id: String,
    /// Syllable count.
    pub units: u32,
    /// Median curve in semitones.
    pub median: Vec<f64>,
}

/// One diagnosed syllable.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiPoint {
    /// Zero-based syllable index.
    pub position: u32,
    /// `-1` lower, `0` none, `1` higher.
    pub direction: i8,
    /// Mean absolute deviation in semitones.
    pub magnitude: f64,
}

/// What the caller must know after one take.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiMeasurement {
    /// Speaker-relative observed curve, `2 * units`.
    pub observed: Vec<f64>,
    /// DTW contour distance.
    pub distance: f64,
    /// Per-syllable deviation, in order.
    pub points: Vec<FfiPoint>,
    /// Register shift against the speaker calibration, `None` when the
    /// caller supplied no calibration.
    pub register_shift: Option<f64>,
    /// Duration wrong for this tone class, `None` when the tone is
    /// unknown to the model.
    pub duration_wrong: Option<bool>,
    /// Share of analysed frames that were voiced.
    pub voiced_ratio: f64,
}

/// A refusal the UI must show instead of a diagnosis.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiRefusal {
    /// Stable reason name.
    pub reason: String,
    /// Learner-facing line.
    pub line: String,
}

/// The gate result.
#[derive(Debug, Clone, uniffi::Enum)]
pub enum FfiGate {
    /// The take can be evaluated.
    Evaluable,
    /// The take cannot be judged; nothing else is reported.
    Refused {
        /// The refusal details.
        refusal: FfiRefusal,
    },
}

/// One dimension's score and candidate code.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiDimension {
    /// Dimension name, e.g. `contour`.
    pub name: String,
    /// Score in `0..=1`, or `None` when not evaluated.
    pub score: Option<f64>,
    /// The code this dimension raises when weakest.
    pub diagnosis: String,
}

/// Short-board aggregate of the dimensions.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiVerdict {
    /// Primary code name, e.g. `ToneContourWrong`.
    pub primary: String,
    /// Other triggered codes, priority-ordered.
    pub secondary: Vec<String>,
    /// Whether anything could be judged.
    pub evaluated: bool,
    /// Dimension names that could not be judged.
    pub not_evaluated: Vec<String>,
    /// The dimension that produced the primary code, if any.
    pub weakest: Option<String>,
}

/// Calibrate a speaker from one clean take.
///
/// # Errors
///
/// Returns [`FfiError::OddPcmLength`], [`FfiError::NoPitch`] or
/// [`FfiError::NoVoiced`].
#[uniffi::export]
pub fn calibrate(pcm16: Vec<u8>, sample_rate: u32) -> Result<FfiCalibration, FfiError> {
    let take = decode(&pcm16, sample_rate)?;
    let calibration = calibrate_take(&take)?;
    Ok(FfiCalibration {
        median_hz: calibration.median_hz,
        p05_hz: calibration.p05_hz,
        p95_hz: calibration.p95_hz,
    })
}

/// A speaker calibration, as returned by [`calibrate`].
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiCalibration {
    /// Median F0 in Hz.
    pub median_hz: f64,
    /// 5% quantile in Hz.
    pub p05_hz: f64,
    /// 95% quantile in Hz.
    pub p95_hz: f64,
}

/// Run the refusal gate.
///
/// # Errors
///
/// Returns [`FfiError::OddPcmLength`] for a malformed buffer.
#[uniffi::export]
pub fn gate(pcm16: Vec<u8>, sample_rate: u32, expected_seconds: f64) -> Result<FfiGate, FfiError> {
    let take = decode(&pcm16, sample_rate)?;
    let track = engine::measurement::f0::estimate(&take.samples, take.sample_rate)
        .ok()
        .flatten();
    Ok(
        match quality_gate(&take, track.as_ref(), expected_seconds) {
            Verdict::Evaluable => FfiGate::Evaluable,
            Verdict::Refused(refusal) => FfiGate::Refused {
                refusal: FfiRefusal {
                    reason: reason_name(refusal.reason).to_owned(),
                    line: engine::analysis::refusal_line(&refusal),
                },
            },
        },
    )
}

/// One tone class and its duration relative to a loose syllable.
#[derive(Debug, Clone, uniffi::Record)]
pub struct FfiTone {
    /// Tone label, e.g. `YinRu`. Language data; the engine keeps it opaque.
    pub name: String,
    /// Duration in loose-syllable units.
    pub duration: f64,
    /// Whether this tone is checked (entering).
    pub checked: bool,
}

/// Measure one take against one template.
///
/// The eight `tones` come from the pack; the engine validates that the
/// checked ones sit inside 0.40-0.60 and the loose ones at 1.0.
///
/// # Errors
///
/// Returns [`FfiError`] for malformed PCM, unusable pitch, a rejected
/// duration model or a template that does not match the take.
#[uniffi::export]
pub fn measure(
    pcm16: Vec<u8>,
    sample_rate: u32,
    template: FfiTemplate,
    tone: String,
    tones: Vec<FfiTone>,
    calibration: Option<FfiCalibration>,
) -> Result<FfiMeasurement, FfiError> {
    let take = decode(&pcm16, sample_rate)?;
    let model = duration_model(&tones)?;
    let calibration = calibration.map(|value| Calibration {
        median_hz: value.median_hz,
        p05_hz: value.p05_hz,
        p95_hz: value.p95_hz,
    });
    let core_template = Template {
        id: template.id,
        units: template.units as usize,
        median: template.median,
    };
    let measurement: CoreMeasurement =
        analyse(&take, &core_template, &model, &tone, calibration.as_ref())?;
    Ok(FfiMeasurement {
        observed: measurement.observed,
        distance: measurement.distance,
        points: measurement
            .points
            .into_iter()
            .map(|point: PointDiagnosis| FfiPoint {
                position: point.position as u32,
                direction: match point.direction {
                    engine::scoring::distance::Direction::Higher => 1,
                    engine::scoring::distance::Direction::None => 0,
                    engine::scoring::distance::Direction::Lower => -1,
                },
                magnitude: point.magnitude,
            })
            .collect(),
        register_shift: measurement.register_shift,
        duration_wrong: measurement.duration_wrong,
        voiced_ratio: measurement.voiced_ratio,
    })
}

/// Turn a measurement into dimensions and then into one verdict.
///
/// `scores` carries the dimension name, score and candidate code in the
/// order the caller built them; the engine never invents a dimension.
///
/// # Errors
///
/// Returns [`FfiError::UnknownDimension`] or [`FfiError::UnknownCode`]
/// rather than silently substituting a code the caller did not ask for.
#[uniffi::export]
pub fn verdict(dimensions: Vec<FfiDimension>) -> Result<FfiVerdict, FfiError> {
    let mut converted: Vec<Dimension> = Vec::with_capacity(dimensions.len());
    for dimension in dimensions {
        let name = dimension_name(&dimension.name)?;
        let code = parse_code(&dimension.diagnosis).ok_or(FfiError::UnknownCode {
            name: dimension.diagnosis.clone(),
        })?;
        converted.push(Dimension {
            name,
            score: dimension.score,
            diagnosis: code,
        });
    }
    let aggregate = aggregate(&converted);
    Ok(FfiVerdict {
        primary: aggregate.primary.to_string(),
        secondary: aggregate
            .secondary
            .iter()
            .map(ToString::to_string)
            .collect(),
        evaluated: aggregate.evaluated,
        not_evaluated: aggregate
            .not_evaluated
            .iter()
            .map(|name| (*name).to_owned())
            .collect(),
        weakest: aggregate.weakest.map(str::to_owned),
    })
}

/// The content version the client must show with every attempt (PR21).
#[uniffi::export]
#[must_use]
pub fn content_version() -> String {
    env!("CARGO_PKG_VERSION").to_owned()
}

/// The seven diagnosis code names, in priority order.
#[uniffi::export]
#[must_use]
pub fn diagnosis_codes() -> Vec<String> {
    DiagnosisCode::ALL.iter().map(ToString::to_string).collect()
}

/// The number of calls in this surface; the test asserts it stays 7.
#[must_use]
pub const fn call_count() -> u32 {
    7
}

fn decode(pcm16: &[u8], sample_rate: u32) -> Result<Take, FfiError> {
    take_from_pcm16(pcm16, sample_rate).ok_or(FfiError::OddPcmLength)
}

/// Build the duration model from caller-supplied tone data.
fn duration_model(tones: &[FfiTone]) -> Result<DurationModel, FfiError> {
    let mut per_tone = BTreeMap::new();
    let mut checked = Vec::new();
    for tone in tones {
        per_tone.insert(tone.name.clone(), tone.duration);
        if tone.checked {
            checked.push(tone.name.clone());
        }
    }
    from_inventory(&per_tone, &checked).map_err(|error| FfiError::BadDurationModel {
        reason: format!("{error:?}"),
    })
}

fn reason_name(reason: RefusalReason) -> &'static str {
    match reason {
        RefusalReason::LowSnr => "low_snr",
        RefusalReason::LowVoicedRatio => "low_voiced_ratio",
        RefusalReason::Clipping => "clipping",
        RefusalReason::Duration => "duration",
    }
}

fn parse_code(name: &str) -> Option<DiagnosisCode> {
    DiagnosisCode::ALL
        .iter()
        .copied()
        .find(|code| code.to_string() == name)
}

/// Dimension names are static strings in the core, so the FFI interns
/// the known set and rejects anything else.
fn dimension_name(name: &str) -> Result<&'static str, FfiError> {
    const NAMES: [&str; 3] = ["contour", "register", "duration"];
    NAMES
        .iter()
        .find(|known| **known == name)
        .copied()
        .ok_or_else(|| FfiError::UnknownDimension {
            name: name.to_owned(),
        })
}
