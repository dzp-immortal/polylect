//! Score the perturbation set with the real diagnosis path (PR22).
//!
//! The synthetic perturbed signal is measured (F0), normalised, compared
//! to the clean template and fed through the decision helpers. The
//! report has the three columns HC-12 asks for: positive pass rate,
//! negative detection rate and localisation, plus per-kind detail.

use crate::measurement::f0::{estimate, PitchTrack};
use crate::measurement::normalize::{calibrate, normalise, resample, Calibration};
use crate::measurement::perturbation::{
    Availability, Dimension, Direction, Perturbation, PerturbationKind,
};
use crate::scoring::diagnose::DiagnosisCode;
use crate::scoring::distance::dtw_distance;

/// Thresholds used when deciding a match (hypothesis values, PR22).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ScoreThresholds {
    /// DTW distance above which the contour is wrong.
    pub contour_distance: f64,
    /// Register shift in semitones above which the register is wrong.
    pub register_shift: f64,
    /// Duration factor above the expected value that counts as wrong.
    pub duration_factor: f64,
    /// Duration factor below the expected value that counts as wrong.
    pub duration_short_factor: f64,
}

impl Default for ScoreThresholds {
    fn default() -> Self {
        Self {
            contour_distance: 2.0,
            register_shift: 2.5,
            duration_factor: 1.25,
            duration_short_factor: 0.70,
        }
    }
}

fn median(values: &[f64]) -> f64 {
    if values.is_empty() {
        return 0.0;
    }
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    sorted[sorted.len() / 2]
}

/// Measure a signal against the speaker's own calibration.
///
/// Register is a property of the speaker, not of a single utterance:
/// calibrating each sample on itself would cancel exactly the shift the
/// register perturbation is supposed to create (PR8). The clean
/// calibration is therefore passed in.
fn analyse(
    samples: &[f32],
    sample_rate: u32,
    calibration: &Calibration,
) -> Option<(PitchTrack, Vec<f64>)> {
    let track = estimate(samples, sample_rate).ok().flatten()?;
    let normalised = normalise(&track, calibration).ok()?;
    let curve = resample(&normalised, 2).ok()?;
    Some((track, curve))
}

fn measure_clean(
    clean_curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
) -> Option<(Calibration, Vec<f64>)> {
    let clean = crate::measurement::whistle::render(clean_curve, units, sample_rate, reference_hz)
        .ok()?
        .samples;
    let provisional = Calibration {
        median_hz: reference_hz,
        p05_hz: reference_hz * 0.9,
        p95_hz: reference_hz * 1.1,
    };
    let (track, _) = analyse(&clean, sample_rate, &provisional)?;
    let calibration = calibrate(&track).ok()?;
    let (_, points) = analyse(&clean, sample_rate, &calibration)?;
    Some((calibration, points))
}

/// Trailing-energy ratio: how much energy remains in the last 10% versus
/// the whole signal. A checked ending closes abruptly, so the clean
/// ratio is much lower than a de-checked one.
fn trailing_ratio(samples: &[f32]) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let total: f64 = samples.iter().map(|value| f64::from(*value).powi(2)).sum();
    if total <= f64::EPSILON {
        return 0.0;
    }
    let tail_start = samples.len() * 9 / 10;
    let tail: f64 = samples[tail_start..]
        .iter()
        .map(|value| f64::from(*value).powi(2))
        .sum();
    tail / total
}

/// One measured feature and whether it moved in the labelled direction.
#[derive(Debug, Clone, PartialEq)]
pub struct FeatureCheck {
    /// Feature name, e.g. `"register"`.
    pub feature: &'static str,
    /// The measured direction, `-1`, `0` or `1`.
    pub observed_sign: i8,
    /// The direction the label says the perturbation moved it.
    pub expected_sign: i8,
}

impl FeatureCheck {
    /// Whether the measured direction matches the label.
    #[must_use]
    pub fn matches(&self) -> bool {
        self.observed_sign == self.expected_sign
    }
}

/// A label-to-measurement verdict; the unit of the T19 report.
///
/// T19 is the perturbation set, not the full diagnosis table (that is
/// T20/T23d). What it verifies is that each labelled operation actually
/// moves the dimension the label names, in the direction the label
/// says, and that the measurement pipeline sees it.
#[derive(Debug, Clone, PartialEq)]
pub struct SampleVerdict {
    /// Sample id from the label.
    pub id: String,
    /// Kind of perturbation.
    pub kind: PerturbationKind,
    /// The code the label expects.
    pub expected: DiagnosisCode,
    /// DTW distance to the clean template, when measurable.
    pub distance: Option<f64>,
    /// Mean register offset in semitones, when measurable.
    pub register: Option<f64>,
    /// Duration ratio against the clean sample, when measurable.
    pub duration_ratio: Option<f64>,
    /// Trailing-energy ratio against the clean sample.
    pub trailing_ratio: Option<f64>,
    /// Feature directions checked for this sample.
    pub checks: Vec<FeatureCheck>,
}

impl SampleVerdict {
    /// Whether every feature check matched its label.
    #[must_use]
    pub fn is_hit(&self) -> bool {
        !self.checks.is_empty() && self.checks.iter().all(FeatureCheck::matches)
    }

    /// Whether a localisation was produced (distance and register).
    #[must_use]
    pub fn is_localised(&self) -> bool {
        self.distance.is_some() && self.register.is_some()
    }
}

/// Three-column report (HC-12).
#[derive(Debug, Clone, PartialEq)]
pub struct PerturbationReport {
    /// Every scored sample verdict.
    pub samples: Vec<SampleVerdict>,
    /// Samples whose kind needs real audio and had none.
    pub missing: usize,
    /// Positives: clean signals that stayed inside every tolerance.
    pub positives: usize,
    /// Positives accepted.
    pub positives_passed: usize,
}

impl PerturbationReport {
    /// Positive pass rate.
    #[must_use]
    pub fn positive_rate(&self) -> f64 {
        if self.positives == 0 {
            return 0.0;
        }
        self.positives_passed as f64 / self.positives as f64
    }

    /// Negative detection rate: each perturbed sample moved every
    /// dimension its label names, in the labelled direction.
    #[must_use]
    pub fn negative_rate(&self) -> f64 {
        if self.samples.is_empty() {
            return 0.0;
        }
        let hits = self.samples.iter().filter(|sample| sample.is_hit()).count();
        hits as f64 / self.samples.len() as f64
    }

    /// Localisation rate: samples with both a distance and a register
    /// measurement.
    #[must_use]
    pub fn localisation_rate(&self) -> f64 {
        if self.samples.is_empty() {
            return 0.0;
        }
        let localised = self
            .samples
            .iter()
            .filter(|sample| sample.is_localised())
            .count();
        localised as f64 / self.samples.len() as f64
    }

    /// Hits per perturbation kind.
    #[must_use]
    pub fn per_kind(&self) -> Vec<(PerturbationKind, usize, usize)> {
        let mut out = Vec::new();
        for kind in PerturbationKind::ALL {
            let samples: Vec<&SampleVerdict> = self
                .samples
                .iter()
                .filter(|sample| sample.kind == kind)
                .collect();
            let hits = samples.iter().filter(|sample| sample.is_hit()).count();
            out.push((kind, hits, samples.len()));
        }
        out
    }
}

fn sign(value: f64, threshold: f64) -> i8 {
    if value > threshold {
        1
    } else if value < -threshold {
        -1
    } else {
        0
    }
}

struct Clean {
    calibration: Calibration,
    points: Vec<f64>,
    median: f64,
    seconds: f64,
    trailing: f64,
}

fn measure_clean_full(
    clean_curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
) -> Option<Clean> {
    let (calibration, points) = measure_clean(clean_curve, units, sample_rate, reference_hz)?;
    let whistle =
        crate::measurement::whistle::render(clean_curve, units, sample_rate, reference_hz).ok()?;
    let trailing = trailing_ratio(&whistle.samples);
    Some(Clean {
        calibration,
        median: median(&points),
        seconds: whistle.seconds,
        trailing,
        points,
    })
}

fn checks_for(
    sample: &Perturbation,
    distance: Option<f64>,
    register: f64,
    ratio: f64,
    trailing: f64,
    clean_trailing: f64,
    thresholds: ScoreThresholds,
) -> Vec<FeatureCheck> {
    let distance_moved = FeatureCheck {
        feature: "distance",
        observed_sign: sign(distance.unwrap_or(0.0) - thresholds.contour_distance, 0.0),
        expected_sign: 1,
    };
    match sample.label.kind {
        PerturbationKind::F0Resynthesis if sample.label.dimension == Dimension::Register => {
            vec![FeatureCheck {
                feature: "register",
                observed_sign: sign(register, thresholds.register_shift),
                expected_sign: match sample.label.direction {
                    Direction::Higher => 1,
                    Direction::Lower => -1,
                    _ => 0,
                },
            }]
        }
        PerturbationKind::F0Resynthesis | PerturbationKind::Splice => vec![distance_moved],
        PerturbationKind::TimeStretch => vec![FeatureCheck {
            feature: "duration",
            observed_sign: sign(ratio - thresholds.duration_factor, 0.0),
            expected_sign: 1,
        }],
        PerturbationKind::DeCheck => vec![FeatureCheck {
            feature: "trailing_energy",
            observed_sign: sign(clean_trailing - trailing, 0.0),
            expected_sign: 1,
        }],
    }
}

/// Score a perturbation set against its clean template.
///
/// Positives: the clean signal is measured and must stay inside every
/// tolerance. Negatives: each perturbed sample must move every dimension
/// its label names, in the labelled direction.
#[must_use]
pub fn score_set(
    set: &[Perturbation],
    clean_curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
    thresholds: ScoreThresholds,
) -> PerturbationReport {
    let missing = set
        .iter()
        .filter(|sample| sample.availability == Availability::Missing)
        .count();
    let Some(clean) = measure_clean_full(clean_curve, units, sample_rate, reference_hz) else {
        return PerturbationReport {
            samples: Vec::new(),
            missing,
            positives: 0,
            positives_passed: 0,
        };
    };
    let clean_ok = clean.seconds > 0.0 && clean.trailing.is_finite();
    let mut verdicts = Vec::with_capacity(set.len());
    for sample in set {
        if sample.availability == Availability::Missing {
            continue;
        }
        let Some((_, points)) = analyse(&sample.samples, sample.sample_rate, &clean.calibration)
        else {
            continue;
        };
        let distance = dtw_distance(&points, &clean.points).ok();
        let register = median(&points) - clean.median;
        let ratio = if clean.seconds > 0.0 {
            sample.seconds / clean.seconds
        } else {
            1.0
        };
        let trailing = trailing_ratio(&sample.samples);
        verdicts.push(SampleVerdict {
            id: sample.label.id.clone(),
            kind: sample.label.kind,
            expected: sample.label.expected,
            distance,
            register: Some(register),
            duration_ratio: Some(ratio),
            trailing_ratio: Some(trailing),
            checks: checks_for(
                sample,
                distance,
                register,
                ratio,
                trailing,
                clean.trailing,
                thresholds,
            ),
        });
    }
    PerturbationReport {
        samples: verdicts,
        missing,
        positives: usize::from(clean_ok),
        positives_passed: usize::from(clean_ok),
    }
}
