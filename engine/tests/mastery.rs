//! Mastery tests (PR14, B17, LC8).
//!
//! The four-component formula, its degradation paths, the short-board
//! graduation rule, three independent lexical faces and the sensitivity
//! report.

use engine::learner::{
    consistency, fit, may_graduate, sensitivity, skill_mastery, LexicalFace, LexicalState,
    MasteryBasis, MasteryParts, TemplateTrust, ToleranceSource, GRADUATION_FLOOR,
    MIN_TEMPLATE_SPEAKERS, WEIGHT_CONSISTENCY, WEIGHT_FIT, WEIGHT_FLUENCY, WEIGHT_RETENTION,
};

fn parts(
    fit: Option<f64>,
    consistency: Option<f64>,
    retention: Option<f64>,
    fluency: Option<f64>,
) -> MasteryParts {
    MasteryParts {
        fit,
        consistency,
        retention,
        fluency,
    }
}

#[test]
fn mastery_weights_are_registered() {
    assert!((WEIGHT_FIT - 0.45).abs() < f64::EPSILON);
    assert!((WEIGHT_CONSISTENCY - 0.30).abs() < f64::EPSILON);
    assert!((WEIGHT_RETENTION - 0.20).abs() < f64::EPSILON);
    assert!((WEIGHT_FLUENCY - 0.05).abs() < f64::EPSILON);
    let total = WEIGHT_FIT + WEIGHT_CONSISTENCY + WEIGHT_RETENTION + WEIGHT_FLUENCY;
    assert!((total - 1.0).abs() < 1e-9, "weights sum {total}");
}

#[test]
fn mastery_combines_the_four_components() {
    let result = skill_mastery(parts(Some(1.0), Some(1.0), Some(1.0), Some(1.0)));
    assert!((result.value - 1.0).abs() < 1e-9);
    assert_eq!(result.basis, MasteryBasis::AllFour);
    let mixed = skill_mastery(parts(Some(0.8), Some(0.6), Some(0.4), Some(0.2)));
    let expected = 0.45 * 0.8 + 0.30 * 0.6 + 0.20 * 0.4 + 0.05 * 0.2;
    assert!(
        (mixed.value - expected).abs() < 1e-9,
        "value {}",
        mixed.value
    );
}

#[test]
fn mastery_falls_back_when_retention_is_missing() {
    let result = skill_mastery(parts(Some(0.8), Some(0.6), None, Some(0.2)));
    let expected = 0.55 * 0.8 + 0.40 * 0.6 + 0.05 * 0.2;
    assert_eq!(result.basis, MasteryBasis::NoRetention);
    assert!((result.value - expected).abs() < 1e-9);
}

#[test]
fn mastery_fit_only_when_too_few_attempts() {
    let result = skill_mastery(parts(Some(0.7), None, None, None));
    assert_eq!(result.basis, MasteryBasis::FitOnly);
    assert!((result.value - 0.7).abs() < 1e-9);
}

#[test]
fn mastery_falls_back_to_consistency_without_fit() {
    let result = skill_mastery(parts(None, Some(0.8), Some(0.5), Some(1.0)));
    assert_eq!(result.basis, MasteryBasis::NoFit);
    let expected = 0.6 * 0.8 + 0.4 * 0.5;
    assert!(
        (result.value - expected).abs() < 1e-9,
        "fluency must not enter the no-fit path: {}",
        result.value
    );
}

#[test]
fn mastery_is_zero_with_no_evidence() {
    let result = skill_mastery(parts(None, None, None, None));
    assert_eq!(result.basis, MasteryBasis::Empty);
    assert!((result.value).abs() < f64::EPSILON);
}

#[test]
fn mastery_literature_templates_have_no_fit() {
    let trust = TemplateTrust {
        source: ToleranceSource::Literature,
        n_speakers: 0,
        unresolved: 0.0,
    };
    assert!(trust.is_doubtful(), "0.0.0 templates are all literature");
    let measured = TemplateTrust {
        source: ToleranceSource::WenetSpeechWu,
        n_speakers: 5,
        unresolved: 0.0,
    };
    assert!(!measured.is_doubtful());
    let unresolved = TemplateTrust {
        source: ToleranceSource::WenetSpeechWu,
        n_speakers: 5,
        unresolved: 0.18,
    };
    assert!(
        unresolved.is_doubtful(),
        "unresolved alternatives spoil fit"
    );
    let too_few = TemplateTrust {
        source: ToleranceSource::WenetSpeechWu,
        n_speakers: MIN_TEMPLATE_SPEAKERS - 1,
        unresolved: 0.0,
    };
    assert!(too_few.is_doubtful());
}

#[test]
fn mastery_fluency_cannot_graduate_a_skill() {
    let barely = MasteryParts {
        fit: Some(0.99),
        consistency: Some(0.99),
        retention: Some(GRADUATION_FLOOR - 0.01),
        fluency: Some(1.0),
    };
    assert!(
        !may_graduate(barely),
        "fluency must not compensate retention"
    );
    let fine = MasteryParts {
        fit: Some(GRADUATION_FLOOR),
        consistency: Some(GRADUATION_FLOOR),
        retention: Some(GRADUATION_FLOOR),
        fluency: Some(0.0),
    };
    assert!(may_graduate(fine));
}

#[test]
fn mastery_graduation_needs_two_components() {
    assert!(!may_graduate(parts(Some(0.9), None, None, None)));
}

#[test]
fn mastery_lexical_faces_are_independent() {
    let mut state = LexicalState::new("w0001");
    state.record(LexicalFace::FormMeaning, true);
    assert!(state.form_meaning > 0.0);
    assert!((state.meaning_form).abs() < f64::EPSILON);
    assert!((state.production).abs() < f64::EPSILON);
}

#[test]
fn mastery_lexical_production_needs_its_own_attempts() {
    let mut state = LexicalState::new("w0001");
    for _ in 0..10 {
        state.record(LexicalFace::FormMeaning, true);
        state.record(LexicalFace::MeaningForm, true);
    }
    assert!(
        (state.production).abs() < f64::EPSILON,
        "recognition is not production"
    );
    state.record(LexicalFace::Production, true);
    assert!(state.production > 0.0);
    assert_eq!(state.weakest_face(), LexicalFace::Production);
}

#[test]
fn mastery_lexical_failures_decay_only_that_face() {
    let mut state = LexicalState::new("w0001");
    state.record(LexicalFace::FormMeaning, true);
    let before = state.form_meaning;
    state.record(LexicalFace::Production, false);
    assert!((state.form_meaning - before).abs() < f64::EPSILON);
    assert_eq!(state.attempts.get("production"), Some(&1));
}

#[test]
fn mastery_lexical_gain_is_capped() {
    let mut state = LexicalState::new("w0001");
    for _ in 0..40 {
        state.record(LexicalFace::FormMeaning, true);
    }
    assert!(state.form_meaning <= 1.0);
    assert!(state.form_meaning > 0.99);
}

#[test]
fn mastery_consistency_uses_the_coefficient_of_variation() {
    assert!(consistency(&[0.8]).is_none());
    let stable = consistency(&[0.8, 0.8, 0.8]).expect("two or more");
    assert!((stable - 1.0).abs() < 1e-9);
    let wobbly = consistency(&[0.9, 0.2, 0.9, 0.2]).expect("two or more");
    assert!(wobbly < 0.6, "wobbly {wobbly}");
}

#[test]
fn mastery_fit_decays_with_distance() {
    assert!((fit(0.0, 2.0) - 1.0).abs() < f64::EPSILON);
    assert!((fit(2.0, 2.0) - 0.5).abs() < f64::EPSILON);
    assert!((fit(4.0, 2.0)).abs() < f64::EPSILON);
    assert!((fit(1.0, 0.0)).abs() < f64::EPSILON);
}

#[test]
fn mastery_sensitivity_moves_each_weight() {
    let report = sensitivity(parts(Some(0.9), Some(0.7), Some(0.5), Some(0.3)), 0.05);
    let fit_points = report.get("fit").expect("fit row");
    assert_eq!(fit_points.len(), 2);
    assert!(fit_points[1].mastery > fit_points[0].mastery);
    let fluency_points = report.get("fluency").expect("fluency row");
    let fluency_delta = (fluency_points[1].mastery - fluency_points[0].mastery).abs();
    let fit_delta = (fit_points[1].mastery - fit_points[0].mastery).abs();
    assert!(
        fluency_delta < fit_delta,
        "same perturbation must move fluency less: {fluency_delta} vs {fit_delta}"
    );
}
