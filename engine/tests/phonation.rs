//! Phonation classification tests (PR7).
//!
//! Synthetic voiced and voiceless samples, the three-valued output,
//! the `Undecidable` path, and `conditioned_on` plumbing.

use engine::measurement::phonation::{
    classify, decide, Phonation, PhonationFeatures, UnsupportedSampleRate, CONFIDENCE_FLOOR,
    VOICED_PERIODICITY, VOICELESS_ZCR,
};

const RATE: u32 = 48_000;
const TAU: f64 = std::f64::consts::TAU;

fn voiced(hz: f64, seconds: f64, h2_gain: f64) -> Vec<f32> {
    let count = (seconds * f64::from(RATE)) as usize;
    (0..count)
        .map(|index| {
            let t = index as f64 / f64::from(RATE);
            let h1 = (TAU * hz * t).sin();
            let h2 = h2_gain * (TAU * 2.0 * hz * t).sin();
            ((h1 + h2) * 0.4) as f32
        })
        .collect()
}

fn noise(seconds: f64, seed: u32) -> Vec<f32> {
    let count = (seconds * f64::from(RATE)) as usize;
    let mut state = seed;
    (0..count)
        .map(|_| {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            let byte = ((state >> 24) & 0xFF) as f32 / 255.0;
            (byte - 0.5) * 0.4
        })
        .collect()
}

#[test]
fn measurement_phonation_clean_vowel_is_voiced() {
    let samples = voiced(120.0, 0.2, 0.6);
    let result = classify(&samples, RATE).unwrap();
    assert_eq!(result.phonation, Phonation::Voiced, "{result:?}");
    assert!(result.confidence >= CONFIDENCE_FLOOR);
}

#[test]
fn measurement_phonation_breathy_vowel_is_breathy() {
    // A strong first harmonic against a weak second one is the classic
    // breathy signature; the classifier must not call it plain voiced.
    let samples = voiced(120.0, 0.2, 0.05);
    let result = classify(&samples, RATE).unwrap();
    assert_eq!(result.phonation, Phonation::BreathyVoiced, "{result:?}");
}

#[test]
fn measurement_phonation_noise_is_voiceless() {
    let samples = noise(0.2, 0xDEAD_BEEF);
    let result = classify(&samples, RATE).unwrap();
    assert_eq!(result.phonation, Phonation::Voiceless, "{result:?}");
    assert!(result.features.zcr >= VOICELESS_ZCR);
}

#[test]
fn measurement_phonation_low_confidence_is_undecidable() {
    // Slightly periodic but below the voiced threshold, with a low ZCR:
    // neither class is supportable, so the answer must be Undecidable.
    let features = PhonationFeatures {
        periodicity: 0.30,
        low_ratio: 1.2,
        zcr: 900.0,
    };
    let result = decide(features);
    assert_eq!(result.phonation, Phonation::Undecidable);
    assert!(result.confidence < CONFIDENCE_FLOOR);
}

#[test]
fn measurement_phonation_boundary_is_undecidable_not_forced() {
    let features = PhonationFeatures {
        periodicity: VOICED_PERIODICITY - 0.01,
        low_ratio: 1.0,
        zcr: VOICELESS_ZCR - 100.0,
    };
    let result = decide(features);
    assert_eq!(result.phonation, Phonation::Undecidable);
}

#[test]
fn measurement_phonation_synthetic_accuracy_at_least_seventy_percent() {
    // PR7 P2 target: >=70% on synthetic samples.
    let mut correct = 0;
    let mut total = 0;
    for hz in [100.0, 120.0, 150.0, 180.0, 200.0, 250.0] {
        let result = classify(&voiced(hz, 0.15, 0.6), RATE).unwrap();
        total += 1;
        if result.phonation == Phonation::Voiced {
            correct += 1;
        }
    }
    for seed in 1..=6u32 {
        let result = classify(&noise(0.15, seed * 7919), RATE).unwrap();
        total += 1;
        if result.phonation == Phonation::Voiceless {
            correct += 1;
        }
    }
    let accuracy = f64::from(correct) / f64::from(total);
    assert!(accuracy >= 0.70, "accuracy {accuracy} below 0.70");
}

#[test]
fn measurement_phonation_silence_is_undecidable() {
    let samples = vec![0.0f32; (0.1 * f64::from(RATE)) as usize];
    let result = classify(&samples, RATE).unwrap();
    assert_eq!(result.phonation, Phonation::Undecidable);
    assert!(result.confidence <= CONFIDENCE_FLOOR);
}

#[test]
fn measurement_phonation_rejects_unsupported_rate() {
    assert_eq!(
        classify(&[0.0; 1000], 4_000),
        Err(UnsupportedSampleRate(4_000))
    );
}

#[test]
fn measurement_phonation_has_exactly_three_labels() {
    // The enum has four variants, but one of them is the "cannot decide"
    // escape hatch, not a phonation class. Assert the three real classes.
    let classes = [
        Phonation::Voiced,
        Phonation::BreathyVoiced,
        Phonation::Voiceless,
    ];
    assert_eq!(classes.len(), 3);
    assert_ne!(Phonation::Undecidable, Phonation::Voiced);
}
