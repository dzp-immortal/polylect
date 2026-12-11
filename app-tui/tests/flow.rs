//! Interaction-flow tests (T25, PR19, LC2, LC3).

use app_tui::flow::{
    feedback_for, intervention_name, retest_next_action, run_attempt, test_modality, Confidence,
    Step, Verdict,
};
use engine::policy::exercises::{LadderRung, MEANING_PRODUCE_QUOTA};
use engine::scoring::diagnose::{aggregate as aggregate_dimensions, DiagnosisCode, Dimension};
use engine::scoring::distance::{point_diagnosis, Direction};

fn dimensions() -> Vec<Dimension> {
    vec![
        Dimension {
            name: "contour",
            score: Some(0.42),
            diagnosis: DiagnosisCode::ToneContourWrong,
        },
        Dimension {
            name: "register",
            score: Some(0.91),
            diagnosis: DiagnosisCode::ToneRegisterWrong,
        },
        Dimension {
            name: "duration",
            score: Some(0.95),
            diagnosis: DiagnosisCode::DurationWrong,
        },
    ]
}

fn points() -> Vec<engine::scoring::distance::PointDiagnosis> {
    point_diagnosis(&[1.0, 2.0, 3.0, 4.0], &[3.0, 4.0, 5.0, 6.0], 2).expect("points")
}

#[test]
fn flow_verdict_always_has_scope() {
    let aggregate = aggregate_dimensions(&dimensions());
    let verdict = Verdict::from_aggregate(&aggregate, &points(), Confidence::Medium);
    assert_ne!(verdict.scope_line(), "");
    assert!(verdict.evaluated());
    assert!(verdict.countable);
    // A refused attempt still carries a scope line.
    let refused = aggregate_dimensions(&[
        Dimension {
            name: "contour",
            score: None,
            diagnosis: DiagnosisCode::ToneContourWrong,
        },
        Dimension {
            name: "register",
            score: Some(0.9),
            diagnosis: DiagnosisCode::ToneRegisterWrong,
        },
    ]);
    let verdict = Verdict::from_aggregate(&refused, &points(), Confidence::Low);
    assert!(!verdict.evaluated());
    assert_eq!(verdict.primary, DiagnosisCode::NotEvaluable);
    assert!(verdict.scope_line().contains("未评"));
    assert!(!verdict.countable);
}

#[test]
fn flow_verdict_has_no_numeric_score_field() {
    // The type itself must not be able to hold a 0-100 score (PR19).
    let verdict = Verdict {
        primary: DiagnosisCode::ToneContourWrong,
        secondary: Vec::new(),
        evaluated: vec!["contour"],
        not_evaluated: Vec::new(),
        position: Some(0),
        direction: Some("偏低"),
        confidence: Confidence::High,
        countable: true,
    };
    assert_eq!(verdict.scope_line(), "本次评估：全部维度");
    let source = include_str!("../src/flow.rs");
    assert!(
        !source.contains("score: f64"),
        "no raw score on the verdict"
    );
}

#[test]
fn flow_next_step_is_always_present() {
    let aggregate = aggregate_dimensions(&dimensions());
    let outcome = run_attempt(&aggregate, &points(), Confidence::High, 0, false);
    assert_ne!(outcome.next_action.trim(), "");
    assert!(!outcome.feedback.messages.is_empty(), "feedback present");
    assert!(outcome.feedback.validate().is_ok());
}

#[test]
fn flow_feedback_has_confirm_or_correct() {
    for code in DiagnosisCode::ALL {
        for rung in LadderRung::ALL {
            let bundle = feedback_for(code, rung);
            assert!(
                bundle.messages.iter().any(|message| matches!(
                    message.kind,
                    engine::policy::exercises::FeedbackKind::Confirm
                        | engine::policy::exercises::FeedbackKind::Correct
                        | engine::policy::exercises::FeedbackKind::Prompt
                )),
                "{code:?}/{rung:?}"
            );
            assert!(bundle.validate().is_ok(), "{code:?}/{rung:?}");
        }
    }
}

#[test]
fn flow_feedback_has_one_focus_by_default() {
    for code in DiagnosisCode::ALL {
        let bundle = feedback_for(code, LadderRung::Perceive);
        let foci: std::collections::BTreeSet<&str> = bundle
            .messages
            .iter()
            .map(|message| message.focus.as_str())
            .collect();
        assert_eq!(foci.len(), 1, "{code:?} shows one focus: {foci:?}");
    }
}

#[test]
fn flow_confidence_is_a_gesture_not_a_modal() {
    assert_eq!(Confidence::ALL.len(), 3);
    let labels: Vec<&str> = Confidence::ALL.iter().map(|value| value.label()).collect();
    assert_eq!(labels, vec!["没把握", "还行", "很确定"]);
    // A gesture is one tap: the enum has no "dialog" variant and the
    // verdict carries the value directly.
    let aggregate = aggregate_dimensions(&dimensions());
    for confidence in Confidence::ALL {
        let verdict = Verdict::from_aggregate(&aggregate, &points(), confidence);
        assert_eq!(verdict.confidence, confidence);
    }
}

#[test]
fn flow_three_failures_fall_back_to_perception() {
    let aggregate = aggregate_dimensions(&dimensions());
    let first = run_attempt(&aggregate, &points(), Confidence::Low, 0, false);
    assert_eq!(first.rung, LadderRung::Local);
    assert!(!first.needs_human);
    let third = run_attempt(&aggregate, &points(), Confidence::Low, 3, false);
    assert_eq!(third.rung, LadderRung::Perceive);
    assert!(!third.needs_human);
    let worst = run_attempt(&aggregate, &points(), Confidence::Low, 3, true);
    assert!(worst.needs_human);
    assert!(worst.next_action.contains("真人"));
}

#[test]
fn flow_refusal_does_not_count_as_failure() {
    let refused = aggregate_dimensions(&[Dimension {
        name: "contour",
        score: None,
        diagnosis: DiagnosisCode::ToneContourWrong,
    }]);
    let outcome = run_attempt(&refused, &points(), Confidence::Low, 5, true);
    assert_eq!(outcome.verdict.primary, DiagnosisCode::NotEvaluable);
    assert!(!outcome.verdict.countable);
    assert!(!outcome.needs_human, "a refusal is not a failure streak");
    assert_eq!(outcome.rung, LadderRung::Understand);
}

#[test]
fn flow_secondary_codes_are_folded() {
    let aggregate = aggregate_dimensions(&dimensions());
    let outcome = run_attempt(&aggregate, &points(), Confidence::Medium, 0, false);
    assert_eq!(outcome.verdict.primary, DiagnosisCode::ToneContourWrong);
    assert!(
        outcome.verdict.secondary.len() <= 2,
        "secondary folded, not dumped"
    );
}

#[test]
fn flow_intervention_names_are_learner_facing() {
    for name in [
        intervention_name(engine::policy::remediation::Intervention::RegisterModel),
        intervention_name(engine::policy::remediation::Intervention::ContourGesture),
        retest_next_action(engine::policy::remediation::Retest::ReadAloud),
    ] {
        assert_ne!(name, "");
        assert!(!name.contains("Tone"), "no raw code names: {name}");
        assert!(!name.contains("VOT"), "no jargon in the first line: {name}");
    }
}

#[test]
fn flow_test_modality_grades_and_hides_support() {
    let modality = test_modality();
    assert!(modality.may_grade(), "test attempts grade");
    assert!(!modality.show_target);
    assert!(!modality.play_model);
    let practice = engine::policy::exercises::Modality::practice();
    assert!(!practice.may_grade(), "practice never grades");
}

#[test]
fn flow_meaning_quota_matches_the_contract() {
    assert!((MEANING_PRODUCE_QUOTA - 0.30).abs() < f64::EPSILON);
}

#[test]
fn flow_steps_offer_a_new_carrier_at_the_end() {
    let chain = engine::policy::remediation::practice_chain(DiagnosisCode::ToneContourWrong);
    assert_eq!(chain.len(), 3);
    assert_ne!(chain[0].carrier, chain[2].carrier);
    assert_eq!(Step::Retest.name(), "retest");
}

#[test]
fn flow_direction_is_localised_when_points_exist() {
    let aggregate = aggregate_dimensions(&dimensions());
    let points = points();
    let worst = points
        .iter()
        .max_by(|left, right| left.magnitude.total_cmp(&right.magnitude))
        .expect("points");
    let outcome = run_attempt(&aggregate, &points, Confidence::High, 0, false);
    assert_eq!(outcome.verdict.position, Some(worst.position));
    assert!(matches!(
        outcome.verdict.direction,
        Some("偏高" | "偏低" | "无偏差")
    ));
    let no_points: Vec<engine::scoring::distance::PointDiagnosis> = Vec::new();
    let outcome = run_attempt(&aggregate, &no_points, Confidence::High, 0, false);
    assert_eq!(outcome.verdict.position, None);
    assert_eq!(outcome.verdict.direction, None);
}

#[test]
fn flow_point_direction_maps_to_human_words() {
    let higher = point_diagnosis(&[5.0, 5.0], &[3.0, 3.0], 1).expect("points");
    assert_eq!(higher[0].direction, Direction::Higher);
    let aggregate = aggregate_dimensions(&dimensions());
    let outcome = run_attempt(&aggregate, &higher, Confidence::High, 0, false);
    assert_eq!(outcome.verdict.direction, Some("偏高"));
}
