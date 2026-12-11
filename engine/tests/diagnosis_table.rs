//! Decision table tests (PR11, 23-diagnosis-remediation sections 3–4).

use engine::scoring::DiagnosisCode;
use engine::scoring::{decide, decision_matches, Evidence, SkillKind, Thresholds};

fn clean() -> Evidence {
    Evidence {
        refused: false,
        checked_coda: Some(true),
        duration_ratio: Some(0.5),
        voicing_confident: true,
        voicing_ok: Some(true),
        register_shift: Some(0.0),
        shape_ok: Some(true),
        timing_distance: Some(0.0),
    }
}

#[test]
fn diagnosis_table_refusal_beats_everything() {
    let evidence = Evidence {
        refused: true,
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::NotEvaluable);
    assert_eq!(decision.secondary, Vec::new());
}

#[test]
fn diagnosis_table_clean_signal_passes() {
    let decision = decide(&clean(), SkillKind::Loose, Thresholds::default());
    assert!(decision.is_clean());
}

#[test]
fn diagnosis_table_entering_missing_precedes_duration() {
    let evidence = Evidence {
        checked_coda: Some(false),
        duration_ratio: Some(0.5),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Entering, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::EnteringMissing);
    assert!(!decision.secondary.contains(&DiagnosisCode::DurationWrong));
}

#[test]
fn diagnosis_table_entering_missing_needs_a_short_ratio() {
    let evidence = Evidence {
        checked_coda: Some(false),
        duration_ratio: Some(0.9),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Entering, Thresholds::default());
    assert_ne!(decision.primary, DiagnosisCode::EnteringMissing);
}

#[test]
fn diagnosis_table_duration_wrong_uses_the_band() {
    let evidence = Evidence {
        duration_ratio: Some(0.2),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Entering, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::DurationWrong);
}

#[test]
fn diagnosis_table_voicing_precedes_register() {
    let evidence = Evidence {
        voicing_ok: Some(false),
        register_shift: Some(4.0),
        shape_ok: Some(true),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::VoicingWrong);
    assert!(decision
        .secondary
        .contains(&DiagnosisCode::ToneRegisterWrong));
}

#[test]
fn diagnosis_table_low_confidence_voicing_is_not_reported() {
    let evidence = Evidence {
        voicing_confident: false,
        voicing_ok: Some(false),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert!(!decision.secondary.contains(&DiagnosisCode::VoicingWrong));
    assert_eq!(decision.primary, DiagnosisCode::ToneContourWrong);
}

#[test]
fn diagnosis_table_register_beats_contour_on_overlap() {
    let evidence = Evidence {
        register_shift: Some(4.0),
        shape_ok: Some(false),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::ToneRegisterWrong);
    assert!(decision
        .secondary
        .contains(&DiagnosisCode::ToneContourWrong));
}

#[test]
fn diagnosis_table_contour_alone_is_reported() {
    let evidence = Evidence {
        shape_ok: Some(false),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::ToneContourWrong);
}

#[test]
fn diagnosis_table_timing_is_the_lowest_priority() {
    let evidence = Evidence {
        timing_distance: Some(0.9),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert_eq!(decision.primary, DiagnosisCode::ToneTimingWrong);
}

#[test]
fn diagnosis_table_matches_uses_the_primary_only() {
    let evidence = Evidence {
        voicing_ok: Some(false),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Loose, Thresholds::default());
    assert!(decision_matches(&decision, DiagnosisCode::VoicingWrong));
    assert!(!decision_matches(
        &decision,
        DiagnosisCode::ToneContourWrong
    ));
}

#[test]
fn diagnosis_table_secondary_is_priority_ordered() {
    let evidence = Evidence {
        checked_coda: Some(false),
        duration_ratio: Some(0.1),
        voicing_ok: Some(false),
        register_shift: Some(5.0),
        shape_ok: Some(false),
        ..clean()
    };
    let decision = decide(&evidence, SkillKind::Entering, Thresholds::default());
    let mut sorted = decision.secondary.clone();
    sorted.sort_by_key(|code| code.priority());
    assert_eq!(decision.secondary, sorted);
}

#[test]
fn diagnosis_table_refusal_label_is_human() {
    assert_eq!(engine::scoring::refusal_label("snr"), "环境噪声太大");
    assert_ne!(engine::scoring::refusal_label("other"), "");
}
