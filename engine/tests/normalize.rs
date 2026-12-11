//! Speaker normalisation tests (PR8).
//!
//! Relative semitones, resampling to 2n, and the drift thresholds.

use engine::measurement::f0::{estimate, Frame, PitchTrack};
use engine::measurement::normalize::{
    calibrate, drift, normalise, resample, to_semitones, Calibration, DriftVerdict, NormaliseError,
    NormalisedCurve, Point, DRIFT_CHANGE_DEVICE, DRIFT_RECALIBRATE, DRIFT_SAME_DAY,
    POINTS_PER_UNIT,
};

const RATE: u32 = 48_000;

fn tone(hz: f64, seconds: f64) -> Vec<f32> {
    let count = (seconds * f64::from(RATE)) as usize;
    (0..count)
        .map(|index| {
            let t = index as f64 / f64::from(RATE);
            (std::f64::consts::TAU * hz * t).sin() as f32
        })
        .collect()
}

fn calibration(median: f64) -> Calibration {
    Calibration {
        median_hz: median,
        p05_hz: median * 0.9,
        p95_hz: median * 1.1,
    }
}

fn curve(values: &[Option<f64>]) -> NormalisedCurve {
    NormalisedCurve {
        points: values
            .iter()
            .map(|value| Point { semitones: *value })
            .collect(),
    }
}

#[test]
fn measurement_normalize_octave_is_twelve_semitones() {
    let reference = calibration(150.0);
    assert!((to_semitones(300.0, &reference).unwrap() - 12.0).abs() < 1e-9);
    assert!((to_semitones(75.0, &reference).unwrap() + 12.0).abs() < 1e-9);
    assert!(to_semitones(150.0, &reference).unwrap().abs() < 1e-9);
}

#[test]
fn measurement_normalize_rejects_bad_calibration() {
    let bad = calibration(0.0);
    assert_eq!(
        to_semitones(150.0, &bad),
        Err(NormaliseError::EmptyCalibration)
    );
}

#[test]
fn measurement_normalize_calibrate_reports_median_and_quantiles() {
    let samples = tone(180.0, 0.8);
    let track = estimate(&samples, RATE).unwrap().unwrap();
    let result = calibrate(&track).unwrap();
    assert!((result.median_hz - 180.0).abs() / 180.0 < 0.05);
    assert!(result.p05_hz <= result.median_hz);
    assert!(result.median_hz <= result.p95_hz);
}

#[test]
fn measurement_normalize_calibrate_rejects_unvoiced_track() {
    let track = PitchTrack {
        median_hz: 0.0,
        voiced_ratio: 0.0,
        frames: vec![Frame {
            time_ms: 0.0,
            semitones: None,
            hz: None,
        }],
    };
    assert_eq!(calibrate(&track), Err(NormaliseError::NoVoiced));
}

#[test]
fn measurement_normalize_normalise_curve_keeps_voicing_shape() {
    let track = PitchTrack {
        median_hz: 150.0,
        voiced_ratio: 0.5,
        frames: vec![
            Frame {
                time_ms: 0.0,
                semitones: None,
                hz: Some(150.0),
            },
            Frame {
                time_ms: 10.0,
                semitones: None,
                hz: None,
            },
            Frame {
                time_ms: 20.0,
                semitones: None,
                hz: Some(300.0),
            },
        ],
    };
    let result = normalise(&track, &calibration(150.0)).unwrap();
    let values = result.semitones();
    assert!(values[0].unwrap().abs() < 1e-9);
    assert_eq!(values[1], None);
    assert!((values[2].unwrap() - 12.0).abs() < 1e-9);
}

#[test]
fn measurement_normalize_resample_returns_two_points_per_unit() {
    let values = [Some(0.0), Some(1.0), Some(2.0), Some(3.0), Some(4.0)];
    let result = resample(&curve(&values), 3).unwrap();
    assert_eq!(result.len(), 3 * POINTS_PER_UNIT);
    assert!((result[0] - 0.0).abs() < 1e-9);
    assert!((result[result.len() - 1] - 4.0).abs() < 1e-9);
}

#[test]
fn measurement_normalize_resample_fills_unvoiced_gaps() {
    let values = [Some(0.0), None, None, Some(3.0)];
    let result = resample(&curve(&values), 2).unwrap();
    assert_eq!(result.len(), 4);
    assert!(result.iter().all(|value| value.is_finite()));
    assert!(result[0] < result[3]);
}

#[test]
fn measurement_normalize_resample_rejects_zero_units_and_empty_curve() {
    assert_eq!(
        resample(&curve(&[Some(0.0)]), 0),
        Err(NormaliseError::ZeroUnits)
    );
    assert_eq!(
        resample(&curve(&[None, None]), 2),
        Err(NormaliseError::NoVoiced)
    );
}

#[test]
fn measurement_normalize_drift_thresholds_are_classified() {
    let reference = calibration(150.0);
    let cases = [
        (1.02, DriftVerdict::SameDay),
        (1.08, DriftVerdict::Microphone),
        (1.12, DriftVerdict::Device),
        (1.20, DriftVerdict::Recalibrate),
        (0.95, DriftVerdict::SameDay),
    ];
    for (factor, expected) in cases {
        let later = calibration(150.0 * factor);
        let result = drift(&reference, &later);
        assert_eq!(result.verdict, expected, "factor {factor}");
    }
}

#[test]
fn measurement_normalize_drift_constants_match_the_spec() {
    assert!((DRIFT_SAME_DAY - 0.05).abs() < f64::EPSILON);
    assert!((DRIFT_CHANGE_DEVICE - 0.10).abs() < f64::EPSILON);
    assert!((DRIFT_RECALIBRATE - 0.15).abs() < f64::EPSILON);
}

#[test]
fn measurement_normalize_normalized_length_is_two_n() {
    let samples = tone(200.0, 0.5);
    let track = estimate(&samples, RATE).unwrap().unwrap();
    let result = normalise(&track, &calibration(track.median_hz)).unwrap();
    let resampled = resample(&result, 4).unwrap();
    assert_eq!(resampled.len(), 8);
}
