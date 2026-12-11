//! Speaker normalisation (PR8).
//!
//! Absolute F0 becomes relative semitones around the speaker's own
//! calibration median:
//!
//! ```text
//! st = 12 * log2(f / f_median)
//! ```
//!
//! A calibration is a few seconds of speech (the spec says ~10 s, a few
//! yin-ping words). It records the median and the 5%/95% quantiles. A
//! later utterance is converted with the stored median; the observed
//! curve is resampled to `2 * n` points so it lines up with the
//! template.
//!
//! Drift budgets (PR8): within 5% across days, 10% across microphones
//! or devices, and above 15% the caller must ask for recalibration and
//! mark the session low-confidence.

use crate::measurement::f0::PitchTrack;

/// Cross-day drift budget.
pub const DRIFT_SAME_DAY: f64 = 0.05;
/// Cross-microphone drift budget.
pub const DRIFT_CHANGE_MIC: f64 = 0.10;
/// Cross-device drift budget.
pub const DRIFT_CHANGE_DEVICE: f64 = 0.10;
/// Above this drift the session must be recalibrated and marked low confidence.
pub const DRIFT_RECALIBRATE: f64 = 0.15;
/// Number of curve points per syllable unit in a template alignment.
pub const POINTS_PER_UNIT: usize = 2;
/// Default calibration length in seconds (PR8).
pub const CALIBRATION_SECONDS: f64 = 10.0;

/// Drift between two calibrations, as a fraction of the reference median.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Drift {
    /// Absolute relative difference: `|a - b| / a`.
    pub ratio: f64,
    /// Which budget the drift exceeds, if any.
    pub verdict: DriftVerdict,
}

/// The drift classification the caller must act on.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DriftVerdict {
    /// Within the same-day budget.
    SameDay,
    /// Within the microphone budget but outside same-day.
    Microphone,
    /// Within the device budget but outside microphone.
    Device,
    /// Above the recalibration threshold.
    Recalibrate,
}

/// One calibration measurement.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Calibration {
    /// Median F0 in Hz.
    pub median_hz: f64,
    /// 5% quantile in Hz.
    pub p05_hz: f64,
    /// 95% quantile in Hz.
    pub p95_hz: f64,
}

/// A point in relative semitones.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Point {
    /// `12 * log2(f / median)`; `None` keeps an unvoiced frame's place.
    pub semitones: Option<f64>,
}

/// A normalised pitch curve.
#[derive(Debug, Clone, PartialEq)]
pub struct NormalisedCurve {
    /// Points in time order.
    pub points: Vec<Point>,
}

impl NormalisedCurve {
    /// Number of points.
    #[must_use]
    pub fn len(&self) -> usize {
        self.points.len()
    }

    /// Whether there are no points.
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.points.is_empty()
    }

    /// The semitone values (unvoiced points are `None`).
    #[must_use]
    pub fn semitones(&self) -> Vec<Option<f64>> {
        self.points.iter().map(|point| point.semitones).collect()
    }
}

/// Errors that stop normalisation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NormaliseError {
    /// The calibration has no usable pitch.
    EmptyCalibration,
    /// A curve was asked for zero units.
    ZeroUnits,
    /// The input contains no voiced frame.
    NoVoiced,
}

/// Build a calibration from a measured track.
///
/// # Errors
///
/// Returns [`NormaliseError::NoVoiced`] when the track has no voiced frame.
pub fn calibrate(track: &PitchTrack) -> Result<Calibration, NormaliseError> {
    let mut values: Vec<f64> = track.frames.iter().filter_map(|frame| frame.hz).collect();
    if values.is_empty() {
        return Err(NormaliseError::NoVoiced);
    }
    values.sort_by(f64::total_cmp);
    Ok(Calibration {
        median_hz: quantile(&values, 0.5),
        p05_hz: quantile(&values, 0.05),
        p95_hz: quantile(&values, 0.95),
    })
}

/// Convert absolute Hz to semitones around `calibration.median_hz`.
///
/// # Errors
///
/// Returns [`NormaliseError::EmptyCalibration`] when the median is not
/// a positive, finite number.
pub fn to_semitones(hz: f64, calibration: &Calibration) -> Result<f64, NormaliseError> {
    if !calibration.median_hz.is_finite() || calibration.median_hz <= 0.0 || hz <= 0.0 {
        return Err(NormaliseError::EmptyCalibration);
    }
    Ok(12.0 * (hz / calibration.median_hz).log2())
}

/// Normalise a measured track with a calibration.
///
/// # Errors
///
/// Returns [`NormaliseError::EmptyCalibration`] when the calibration is
/// unusable.
pub fn normalise(
    track: &PitchTrack,
    calibration: &Calibration,
) -> Result<NormalisedCurve, NormaliseError> {
    if !calibration.median_hz.is_finite() || calibration.median_hz <= 0.0 {
        return Err(NormaliseError::EmptyCalibration);
    }
    let points = track
        .frames
        .iter()
        .map(|frame| Point {
            semitones: frame
                .hz
                .map(|hz| 12.0 * (hz / calibration.median_hz).log2()),
        })
        .collect();
    Ok(NormalisedCurve { points })
}

/// Resample a curve to exactly `units * 2` points.
///
/// Linear interpolation over the voiced points (unvoiced gaps are filled
/// by interpolation between their neighbours). The first and last points
/// keep the original endpoints. This matches the template field length
/// contract (`median/p05/p95` have `2 * n` points).
///
/// # Errors
///
/// Returns [`NormaliseError::ZeroUnits`] for `units == 0` and
/// [`NormaliseError::NoVoiced`] when the curve has no voiced point.
pub fn resample(curve: &NormalisedCurve, units: usize) -> Result<Vec<f64>, NormaliseError> {
    if units == 0 {
        return Err(NormaliseError::ZeroUnits);
    }
    let (times, values) = voiced_series(curve);
    if values.is_empty() {
        return Err(NormaliseError::NoVoiced);
    }
    let last = (values.len() - 1) as f64;
    let target = units * POINTS_PER_UNIT;
    Ok((0..target)
        .map(|index| {
            let position = if target == 1 {
                0.0
            } else {
                index as f64 * last / (target - 1) as f64
            };
            interpolate(&times, &values, position)
        })
        .collect())
}

/// Compare two calibrations and classify the drift.
#[must_use]
pub fn drift(reference: &Calibration, later: &Calibration) -> Drift {
    let ratio = if reference.median_hz <= 0.0 {
        f64::INFINITY
    } else {
        (later.median_hz - reference.median_hz).abs() / reference.median_hz
    };
    let verdict = if ratio > DRIFT_RECALIBRATE {
        DriftVerdict::Recalibrate
    } else if ratio > DRIFT_CHANGE_DEVICE.max(DRIFT_CHANGE_MIC) {
        DriftVerdict::Device
    } else if ratio > DRIFT_SAME_DAY {
        DriftVerdict::Microphone
    } else {
        DriftVerdict::SameDay
    };
    Drift { ratio, verdict }
}

fn voiced_series(curve: &NormalisedCurve) -> (Vec<f64>, Vec<f64>) {
    let mut times = Vec::new();
    let mut values = Vec::new();
    for (index, point) in curve.points.iter().enumerate() {
        if let Some(value) = point.semitones {
            times.push(index as f64);
            values.push(value);
        }
    }
    (times, values)
}

fn interpolate(times: &[f64], values: &[f64], position: f64) -> f64 {
    if position <= times[0] {
        return values[0];
    }
    let last = times.len() - 1;
    if position >= times[last] {
        return values[last];
    }
    let mut upper = 1;
    while upper < times.len() && times[upper] < position {
        upper += 1;
    }
    let lower = upper - 1;
    let span = times[upper] - times[lower];
    if span <= f64::EPSILON {
        values[lower]
    } else {
        let fraction = (position - times[lower]) / span;
        values[lower] * (1.0 - fraction) + values[upper] * fraction
    }
}

fn quantile(sorted: &[f64], fraction: f64) -> f64 {
    if sorted.is_empty() {
        return f64::NAN;
    }
    let position = fraction.clamp(0.0, 1.0) * (sorted.len() - 1) as f64;
    let lower = position.floor() as usize;
    let upper = position.ceil() as usize;
    if lower == upper {
        sorted[lower]
    } else {
        let weight = position - lower as f64;
        sorted[lower] * (1.0 - weight) + sorted[upper] * weight
    }
}
