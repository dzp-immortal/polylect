//! F0 extraction tests (PR5, HC-4).
//!
//! Synthetic signals with a known pitch: 100 / 150 / 200 / 250 Hz, plus
//! the onset-skip and unreliable-frame behaviour.

use engine::measurement::f0::{
    estimate, F0Error, FRAME_MS, HOP_MS, MAX_APERIODICITY, MIN_F0_HZ, TONE_ONSET_SKIP_MS,
};

const RATE: u32 = 48_000;

fn tone(hz: f64, seconds: f64, rate: u32) -> Vec<f32> {
    let count = (seconds * f64::from(rate)) as usize;
    (0..count)
        .map(|index| {
            let t = index as f64 / f64::from(rate);
            (std::f64::consts::TAU * hz * t).sin() as f32
        })
        .collect()
}

/// A tone plus a small amount of deterministic noise, as int16-ish floats.
fn noisy_tone(hz: f64, seconds: f64, noise: f32) -> Vec<f32> {
    let mut samples = tone(hz, seconds, RATE);
    let mut state: u32 = 0x1234_5678;
    for sample in &mut samples {
        state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        let byte = ((state >> 24) & 0xFF) as f32;
        let unit = byte / f32::from(u8::MAX) - 0.5;
        *sample += unit * noise;
    }
    samples
}

fn median_of(track: &engine::measurement::f0::PitchTrack) -> f64 {
    let voiced: Vec<f64> = track.semitones().into_iter().flatten().collect();
    let mut sorted = voiced.clone();
    sorted.sort_by(f64::total_cmp);
    sorted[sorted.len() / 2]
}

#[test]
fn measurement_f0_synthetic_pitch_is_within_five_percent() {
    for hz in [100.0, 150.0, 200.0, 250.0] {
        let samples = tone(hz, 0.6, RATE);
        let track = estimate(&samples, RATE)
            .expect("supported rate")
            .expect("voiced signal");
        let error = (track.median_hz - hz).abs() / hz;
        assert!(
            error < 0.05,
            "{hz} Hz measured as {} Hz (error {:.2}%)",
            track.median_hz,
            error * 100.0
        );
    }
}

#[test]
fn measurement_f0_noisy_pitch_stays_within_five_percent() {
    for hz in [100.0, 150.0, 200.0, 250.0] {
        let samples = noisy_tone(hz, 0.6, 0.02);
        let track = estimate(&samples, RATE)
            .expect("supported rate")
            .expect("voiced signal");
        let error = (track.median_hz - hz).abs() / hz;
        assert!(error < 0.05, "{hz} Hz noisy -> {} Hz", track.median_hz);
    }
}

#[test]
fn measurement_f0_output_is_relative_semitones_around_zero() {
    let samples = tone(180.0, 0.6, RATE);
    let track = estimate(&samples, RATE).unwrap().unwrap();
    let semitones = track.semitones();
    let voiced: Vec<f64> = semitones.into_iter().flatten().collect();
    assert!(voiced.len() > 10);
    let median = median_of(&track);
    assert!(median.abs() < 1e-6, "median semitone {median} is not 0");
    assert!(voiced.iter().all(|value| value.abs() < 3.0));
}

#[test]
fn measurement_f0_unvoiced_frames_are_none() {
    // Silence before and after a short tone: the silent frames must be None.
    let mut samples = vec![0.0f32; (0.2 * f64::from(RATE)) as usize];
    samples.extend(tone(200.0, 0.3, RATE));
    samples.extend(vec![0.0f32; (0.2 * f64::from(RATE)) as usize]);
    let track = estimate(&samples, RATE)
        .expect("supported rate")
        .expect("has a voiced middle");
    let semitones = track.semitones();
    assert_eq!(semitones.first(), Some(&None));
    assert_eq!(semitones.last(), Some(&None));
    assert!(semitones.iter().any(Option::is_some));
}

#[test]
fn measurement_f0_pure_silence_is_unreliable() {
    let samples = vec![0.0f32; (0.5 * f64::from(RATE)) as usize];
    assert_eq!(estimate(&samples, RATE), Ok(None));
}

#[test]
fn measurement_f0_onset_is_skipped() {
    // Silence longer than the skip, then a tone: no frame may start before
    // the skip boundary, and the first frame is offset by TONE_ONSET_SKIP_MS.
    let samples = tone(150.0, 0.5, RATE);
    let track = estimate(&samples, RATE).unwrap().unwrap();
    let first = track.frames.first().expect("frames");
    assert!(
        (first.time_ms - TONE_ONSET_SKIP_MS).abs() < HOP_MS,
        "first frame at {} ms",
        first.time_ms
    );
    let expected_count = ((0.5 * 1000.0 - TONE_ONSET_SKIP_MS) / HOP_MS).round() as usize;
    assert!(
        track.frames.len().abs_diff(expected_count) <= 2,
        "{} frames, expected about {expected_count}",
        track.frames.len()
    );
}

#[test]
fn measurement_f0_constants_match_the_contract() {
    assert!((FRAME_MS - 25.0).abs() < f64::EPSILON);
    assert!((HOP_MS - 10.0).abs() < f64::EPSILON);
    assert!((TONE_ONSET_SKIP_MS - 30.0).abs() < f64::EPSILON);
    assert!((MIN_F0_HZ - 60.0).abs() < f64::EPSILON);
    assert!((MAX_APERIODICITY - 0.3).abs() < f64::EPSILON);
}

#[test]
fn measurement_f0_short_input_is_rejected() {
    let samples = vec![0.0f32; 100];
    assert_eq!(estimate(&samples, RATE), Err(F0Error::TooShort));
}

#[test]
fn measurement_f0_unsupported_rate_is_rejected() {
    let samples = vec![0.0f32; 48_000];
    assert_eq!(
        estimate(&samples, 2_000),
        Err(F0Error::UnsupportedSampleRate(2_000))
    );
}
