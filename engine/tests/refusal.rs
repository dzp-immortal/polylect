//! Refusal gate tests (PR9, HC-11).
//!
//! One sample per threshold, refusal precedence, and the accounting rule
//! that a refusal is neither a failure nor mastery.

use engine::measurement::refusal::{
    clipping_ratio, duration_out_of_range, gate, snr_db, RefusalReason, SignalStats, Verdict,
    MAX_CLIPPING_RATIO, MAX_DURATION_FACTOR, MIN_SNR_DB, MIN_VOICED_RATIO,
};

fn ok_stats() -> SignalStats {
    SignalStats {
        snr_db: 30.0,
        voiced_ratio: 0.8,
        clipping_ratio: 0.0,
        duration_s: 0.5,
        expected_s: 0.5,
    }
}

fn refused_reason(stats: SignalStats) -> RefusalReason {
    match gate(stats) {
        Verdict::Refused(refusal) => refusal.reason,
        Verdict::Evaluable => panic!("expected a refusal for {stats:?}"),
    }
}

#[test]
fn measurement_refusal_accepts_a_clean_signal() {
    assert_eq!(gate(ok_stats()), Verdict::Evaluable);
}

#[test]
fn measurement_refusal_low_snr() {
    let stats = SignalStats {
        snr_db: MIN_SNR_DB - 0.1,
        ..ok_stats()
    };
    assert_eq!(refused_reason(stats), RefusalReason::LowSnr);
}

#[test]
fn measurement_refusal_low_voiced_ratio() {
    let stats = SignalStats {
        voiced_ratio: MIN_VOICED_RATIO - 0.01,
        ..ok_stats()
    };
    assert_eq!(refused_reason(stats), RefusalReason::LowVoicedRatio);
}

#[test]
fn measurement_refusal_clipping() {
    let stats = SignalStats {
        clipping_ratio: MAX_CLIPPING_RATIO + 0.001,
        ..ok_stats()
    };
    assert_eq!(refused_reason(stats), RefusalReason::Clipping);
}

#[test]
fn measurement_refusal_duration_too_long() {
    let stats = SignalStats {
        duration_s: 1.5,
        expected_s: 0.5,
        ..ok_stats()
    };
    assert_eq!(refused_reason(stats), RefusalReason::Duration);
}

#[test]
fn measurement_refusal_duration_too_short() {
    let stats = SignalStats {
        duration_s: 0.1,
        expected_s: 0.5,
        ..ok_stats()
    };
    assert_eq!(refused_reason(stats), RefusalReason::Duration);
}

#[test]
fn measurement_refusal_thresholds_are_exact() {
    assert!((MIN_SNR_DB - 15.0).abs() < f64::EPSILON);
    assert!((MIN_VOICED_RATIO - 0.30).abs() < f64::EPSILON);
    assert!((MAX_CLIPPING_RATIO - 0.01).abs() < f64::EPSILON);
    assert!((MAX_DURATION_FACTOR - 2.5).abs() < f64::EPSILON);
}

#[test]
fn measurement_refusal_is_never_a_failure_or_mastery() {
    let stats = SignalStats {
        snr_db: 5.0,
        ..ok_stats()
    };
    match gate(stats) {
        Verdict::Refused(refusal) => {
            assert!(!refusal.counts_as_failure());
            assert!(!refusal.counts_toward_mastery());
        }
        Verdict::Evaluable => panic!("expected refusal"),
    }
}

#[test]
fn measurement_refusal_reason_and_suggestion_are_shown() {
    for reason in [
        RefusalReason::LowSnr,
        RefusalReason::LowVoicedRatio,
        RefusalReason::Clipping,
        RefusalReason::Duration,
    ] {
        let label = reason.label();
        let suggestion = reason.suggestion();
        assert!(label.len() > 2, "label too short: {label}");
        assert!(suggestion.len() > 6, "suggestion too short: {suggestion}");
        assert_ne!(label, suggestion);
    }
    let whisper = RefusalReason::LowVoicedRatio;
    assert!(whisper.label().contains("耳语"));
    assert!(whisper.suggestion().contains("不要耳语"));
}

#[test]
fn measurement_refusal_snr_from_frame_energies() {
    let mut energies = vec![0.0001f64; 9];
    energies.extend(vec![1.0f64; 11]);
    let value = snr_db(&energies).expect("energies");
    assert!(value > 15.0, "snr {value}");
    assert_eq!(snr_db(&[]), None);
}

#[test]
fn measurement_refusal_clipping_ratio_counts_samples() {
    let mut samples = vec![0.1f32; 100];
    samples[0] = 1.0;
    assert!((clipping_ratio(&samples) - 0.01).abs() < 1e-9);
    assert!((clipping_ratio(&[]) - 0.0).abs() < f64::EPSILON);
}

#[test]
fn measurement_refusal_duration_band_is_symmetric() {
    assert!(duration_out_of_range(2.6 * 0.5, 0.5));
    assert!(!duration_out_of_range(2.4 * 0.5, 0.5));
    assert!(duration_out_of_range(0.5 / 2.6, 0.5));
    assert!(!duration_out_of_range(0.5 / 2.4, 0.5));
}
