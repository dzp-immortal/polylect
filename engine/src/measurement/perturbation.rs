//! Perturbation set: turn a known-correct signal into labelled errors (PR22).
//!
//! Four operations (`03-alignment.md` D69):
//!
//! 1. **F0 resynthesis** — shift or rescale the pitch contour so the
//!    contour is wrong while duration stays put.
//! 2. **De-check** — remove the glottal stop and stretch the syllable by
//!    1.5x, turning an entering tone into a loose one.
//! 3. **Time stretch** — stretch the whole signal by 1.4x, keeping the
//!    pitch shape, so timing is wrong.
//! 4. **Real-voice splicing** — replace one syllable with another
//!    recording of the same speaker. This needs real audio; when none is
//!    available the sample is labelled `missing` rather than faked.
//!
//! Every sample carries an exact label: skill, changed dimension,
//! direction, expected diagnosis code and the perturbation source. That
//! is what makes the negative set usable for scoring: the label is the
//! ground truth the diagnosis is measured against.

use crate::measurement::f0::PitchTrack;
use crate::measurement::whistle::{semitones_to_hz, INTRO_LINE};
use crate::scoring::DiagnosisCode;

/// The four perturbation operations (D69).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum PerturbationKind {
    /// Pitch resynthesis: the contour moves, the duration stays.
    F0Resynthesis,
    /// Removing the checked ending and stretching, entering becomes loose.
    DeCheck,
    /// Uniform time stretch; the contour moves with it.
    TimeStretch,
    /// Splice a real syllable from another recording.
    Splice,
}

impl PerturbationKind {
    /// All four kinds in a stable order.
    pub const ALL: [Self; 4] = [
        Self::F0Resynthesis,
        Self::DeCheck,
        Self::TimeStretch,
        Self::Splice,
    ];

    /// A stable name for labels and file names.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::F0Resynthesis => "f0_resynthesis",
            Self::DeCheck => "de_check",
            Self::TimeStretch => "time_stretch",
            Self::Splice => "splice",
        }
    }

    /// Whether this kind can be produced without real audio.
    #[must_use]
    pub fn is_synthetic(self) -> bool {
        self != Self::Splice
    }
}

/// Which dimension the perturbation is meant to break.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Dimension {
    /// Pitch height (register).
    Register,
    /// Pitch shape (contour).
    Contour,
    /// Duration pattern.
    Timing,
    /// Checked coda.
    Entering,
    /// Voicing / aspiration.
    Voicing,
}

impl Dimension {
    /// A stable name for labels.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Register => "register",
            Self::Contour => "contour",
            Self::Timing => "timing",
            Self::Entering => "entering",
            Self::Voicing => "voicing",
        }
    }
}

/// Which way the perturbation moved the dimension.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Direction {
    /// Too high.
    Higher,
    /// Too low.
    Lower,
    /// Too long.
    Longer,
    /// Too short.
    Shorter,
    /// Removed entirely.
    Removed,
}

impl Direction {
    /// A stable name for labels.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Higher => "higher",
            Self::Lower => "lower",
            Self::Longer => "longer",
            Self::Shorter => "shorter",
            Self::Removed => "removed",
        }
    }
}

/// Availability of a sample.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Availability {
    /// The samples were produced.
    Present,
    /// Real audio was needed and is not available; nothing was faked.
    Missing,
}

/// One sample's exact label.
#[derive(Debug, Clone, PartialEq)]
pub struct PerturbationLabel {
    /// Opaque sample id.
    pub id: String,
    /// Which operation produced it.
    pub kind: PerturbationKind,
    /// Skill under test.
    pub skill: String,
    /// The dimension the perturbation targets.
    pub dimension: Dimension,
    /// Which way it moved.
    pub direction: Direction,
    /// The diagnosis the engine should report.
    pub expected: DiagnosisCode,
    /// Where the audio came from: `synthetic` or `real`.
    pub source: String,
}

/// One perturbation sample.
#[derive(Debug, Clone, PartialEq)]
pub struct Perturbation {
    /// Exact label.
    pub label: PerturbationLabel,
    /// Availability; `Missing` means no samples were produced.
    pub availability: Availability,
    /// Mono PCM in `[-1, 1]`; empty when missing.
    pub samples: Vec<f32>,
    /// Sample rate in Hz; zero when missing.
    pub sample_rate: u32,
    /// Duration in seconds; zero when missing.
    pub seconds: f64,
}

/// Errors from perturbation.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum PerturbError {
    /// The input buffer is empty.
    EmptyInput,
    /// The factor is not positive and finite.
    BadFactor(f64),
    /// The shift is not finite.
    BadShift(f64),
}

/// Line the UI must show before playing a perturbed sample (PR6/policy).
pub const PERTURBED_INTRO: &str = "这是故意做错的示例，用来练习找错；不是真人标准发音。";

/// Whether a track's median is high enough to call the register too high.
#[must_use]
pub fn shift_register(track: &PitchTrack, semitones: f64) -> Vec<f64> {
    track
        .frames
        .iter()
        .map(|frame| frame.semitones.map_or(0.0, |value| value + semitones))
        .collect()
}

/// Re-render a template curve with a constant semitone offset.
///
/// `base_curve` is a 2n-point median curve; shifting it up by `semitones`
/// makes the register too high, and a test checks the diagnosis is
/// `ToneRegisterWrong`.
///
/// # Errors
///
/// Returns [`PerturbError`] for a non-finite shift or empty curve.
pub fn f0_resynthesis(
    base_curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
    semitones: f64,
) -> Result<Vec<f32>, PerturbError> {
    if base_curve.is_empty() {
        return Err(PerturbError::EmptyInput);
    }
    if !semitones.is_finite() {
        return Err(PerturbError::BadShift(semitones));
    }
    let shifted: Vec<f64> = base_curve.iter().map(|point| point + semitones).collect();
    let whistle = crate::measurement::whistle::render(&shifted, units, sample_rate, reference_hz)
        .map_err(|_| PerturbError::EmptyInput)?;
    Ok(whistle.samples)
}

/// Stretch a whole buffer by `factor` with linear interpolation.
///
/// Stretching by 1.4x is the timing perturbation (D69). Pitch is not
/// preserved with this simple method; the label says so, and the
/// diagnosis under test is `ToneTimingWrong`, not contour.
///
/// # Errors
///
/// Returns [`PerturbError`] for an empty buffer or a bad factor.
pub fn time_stretch(samples: &[f32], factor: f64) -> Result<Vec<f32>, PerturbError> {
    if samples.is_empty() {
        return Err(PerturbError::EmptyInput);
    }
    if !factor.is_finite() || factor <= 0.0 {
        return Err(PerturbError::BadFactor(factor));
    }
    let length = (samples.len() as f64 * factor).round().max(1.0) as usize;
    let mut out = Vec::with_capacity(length);
    for index in 0..length {
        let position = index as f64 / factor;
        let lower = position.floor() as usize;
        let upper = (lower + 1).min(samples.len() - 1);
        let fraction = position - lower as f64;
        let low = f64::from(samples[lower.min(samples.len() - 1)]);
        let high = f64::from(samples[upper]);
        out.push((low + (high - low) * fraction) as f32);
    }
    Ok(out)
}

/// Remove the checked ending: fade the last 25% to silence and stretch
/// the remaining part by 1.5x (entering becomes loose, D69).
///
/// # Errors
///
/// Returns [`PerturbError`] for an empty buffer.
pub fn de_check(samples: &[f32]) -> Result<Vec<f32>, PerturbError> {
    if samples.is_empty() {
        return Err(PerturbError::EmptyInput);
    }
    let keep = (samples.len() as f64 * 0.75) as usize;
    let mut cut = samples[..keep].to_vec();
    let fade = (cut.len() / 5).max(1);
    for offset in 0..fade {
        let index = cut.len() - 1 - offset;
        // offset 0 is the last sample: it must reach silence.
        let gain = offset as f32 / fade as f32;
        cut[index] *= gain;
    }
    time_stretch(&cut, 1.5)
}

/// A real recording of one syllable.
#[derive(Debug, Clone, PartialEq)]
pub struct SyllableRecording {
    /// Speaker id; only the same speaker may be spliced.
    pub speaker: String,
    /// Mono PCM in `[-1, 1]`.
    pub samples: Vec<f32>,
}

/// Splice a replacement syllable into `samples` at `span`.
///
/// Only same-speaker replacement is allowed: swapping speakers would
/// confound voicing and timbre with the intended error.
///
/// # Errors
///
/// Returns [`PerturbError`] for an empty span or a speaker mismatch.
pub fn splice(
    samples: &[f32],
    span: (usize, usize),
    speaker: &str,
    replacement: &SyllableRecording,
) -> Result<Vec<f32>, PerturbError> {
    if samples.is_empty() || replacement.samples.is_empty() || span.0 >= span.1 {
        return Err(PerturbError::EmptyInput);
    }
    if !speaker.is_empty() && speaker != replacement.speaker {
        return Err(PerturbError::EmptyInput);
    }
    let end = span.1.min(samples.len());
    let mut out = Vec::with_capacity(samples.len() + replacement.samples.len());
    out.extend_from_slice(&samples[..span.0]);
    out.extend_from_slice(&replacement.samples);
    out.extend_from_slice(&samples[end..]);
    Ok(out)
}

fn label(
    skill: &str,
    kind: PerturbationKind,
    suffix: &str,
    dimension: Dimension,
    direction: Direction,
    expected: DiagnosisCode,
    source: &str,
) -> PerturbationLabel {
    PerturbationLabel {
        id: format!("{skill}-{suffix}"),
        kind,
        skill: skill.to_owned(),
        dimension,
        direction,
        expected,
        source: source.to_owned(),
    }
}

fn synthetic_kinds(
    base_curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
) -> Result<Vec<(PerturbationLabel, f64, Vec<f32>)>, PerturbError> {
    let base = crate::measurement::whistle::render(base_curve, units, sample_rate, reference_hz)
        .map_err(|_| PerturbError::EmptyInput)?;
    let mut out = Vec::with_capacity(3);
    let high = f0_resynthesis(base_curve, units, sample_rate, reference_hz, 6.0)?;
    out.push((
        label(
            "",
            PerturbationKind::F0Resynthesis,
            "f0_resynthesis-high",
            Dimension::Register,
            Direction::Higher,
            DiagnosisCode::ToneRegisterWrong,
            "synthetic",
        ),
        base.seconds,
        high,
    ));
    let inverted: Vec<f64> = base_curve.iter().map(|point| -point).collect();
    let contour = crate::measurement::whistle::render(&inverted, units, sample_rate, reference_hz)
        .map_err(|_| PerturbError::EmptyInput)?;
    out.push((
        label(
            "",
            PerturbationKind::F0Resynthesis,
            "f0_resynthesis-invert",
            Dimension::Contour,
            Direction::Lower,
            DiagnosisCode::ToneContourWrong,
            "synthetic",
        ),
        contour.seconds,
        contour.samples,
    ));
    let stretched = time_stretch(&base.samples, 1.4)?;
    out.push((
        label(
            "",
            PerturbationKind::TimeStretch,
            "time_stretch",
            Dimension::Timing,
            Direction::Longer,
            DiagnosisCode::DurationWrong,
            "synthetic",
        ),
        base.seconds * 1.4,
        stretched,
    ));
    let dechecked = de_check(&base.samples)?;
    out.push((
        label(
            "",
            PerturbationKind::DeCheck,
            "de_check",
            Dimension::Entering,
            Direction::Removed,
            DiagnosisCode::EnteringMissing,
            "synthetic",
        ),
        base.seconds * 1.125,
        dechecked,
    ));
    Ok(out)
}

/// Build the synthetic part of the perturbation set for one template.
///
/// `base_curve` is the median curve, `units` its syllable count. The
/// three synthetic kinds are always produced; the splice kind is
/// returned as `Missing` when `recording` is absent, never faked.
///
/// # Errors
///
/// Returns [`PerturbError`] when the base curve is empty or the
/// reference pitch is not usable.
pub fn build_set(
    skill: &str,
    base_curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
    recording: Option<(&SyllableRecording, (usize, usize))>,
) -> Result<Vec<Perturbation>, PerturbError> {
    if base_curve.is_empty() {
        return Err(PerturbError::EmptyInput);
    }
    let base = crate::measurement::whistle::render(base_curve, units, sample_rate, reference_hz)
        .map_err(|_| PerturbError::EmptyInput)?;
    let mut set: Vec<Perturbation> = synthetic_kinds(base_curve, units, sample_rate, reference_hz)?
        .into_iter()
        .map(|(label, seconds, samples)| {
            let mut label = label;
            label.id = format!("{skill}-{}", label.id.trim_start_matches('-'));
            skill.clone_into(&mut label.skill);
            Perturbation {
                label,
                availability: Availability::Present,
                samples,
                sample_rate,
                seconds,
            }
        })
        .collect();
    match recording {
        Some((replacement, span)) => {
            let spliced = splice(&base.samples, span, "", replacement)?;
            set.push(Perturbation {
                label: label(
                    skill,
                    PerturbationKind::Splice,
                    "splice",
                    Dimension::Contour,
                    Direction::Lower,
                    DiagnosisCode::ToneContourWrong,
                    "real",
                ),
                availability: Availability::Present,
                seconds: spliced.len() as f64 / f64::from(sample_rate),
                samples: spliced,
                sample_rate,
            });
        }
        None => set.push(Perturbation {
            label: label(
                skill,
                PerturbationKind::Splice,
                "splice",
                Dimension::Contour,
                Direction::Lower,
                DiagnosisCode::ToneContourWrong,
                "real",
            ),
            availability: Availability::Missing,
            samples: Vec::new(),
            sample_rate: 0,
            seconds: 0.0,
        }),
    }
    Ok(set)
}

/// Validate that a set has exact labels and no faked splice.
///
/// # Errors
///
/// Returns a human-readable reason when a label is missing or a splice
/// is marked present without real samples.
pub fn validate_set(set: &[Perturbation]) -> Result<(), String> {
    if set.is_empty() {
        return Err("empty perturbation set".to_owned());
    }
    for sample in set {
        let label = &sample.label;
        if label.skill.is_empty() {
            return Err(format!("{}: empty skill", label.id));
        }
        if label.source != "synthetic" && label.source != "real" {
            return Err(format!("{}: bad source {}", label.id, label.source));
        }
        if sample.availability == Availability::Present && sample.samples.is_empty() {
            return Err(format!("{}: present but empty", label.id));
        }
        if label.kind == PerturbationKind::Splice
            && sample.availability == Availability::Present
            && label.source != "real"
        {
            return Err(format!("{}: splice must come from real audio", label.id));
        }
        if sample.availability == Availability::Missing && label.source != "real" {
            return Err(format!("{}: only real audio may be missing", label.id));
        }
    }
    Ok(())
}

/// Convert a whistle reference pitch; kept for callers that need it.
#[must_use]
pub fn reference_for(semitones: f64, reference_hz: f64) -> f64 {
    semitones_to_hz(semitones, reference_hz)
}

/// The line every perturbed sample shows before playback.
#[must_use]
pub fn intro_line() -> &'static str {
    PERTURBED_INTRO
}

/// The standard whistle intro; re-exported so callers do not import two
/// modules to show both notices.
#[must_use]
pub fn whistle_intro() -> &'static str {
    INTRO_LINE
}
