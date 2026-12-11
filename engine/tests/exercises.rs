//! Exercise kind, feedback and ladder tests (PR15, LC2, LC3, HC-17).
//!
//! Thirteen kinds in three groups, practice/test separation, the feedback
//! contract, the 30% meaning-production quota and the failure ladder.

use engine::policy::{
    check_meaning_quota, escalate, is_valid_transfer, rung_for, Escalation, ExerciseGroup,
    ExerciseKind, Feedback, FeedbackBundle, FeedbackError, FeedbackKind, LadderRung, Modality,
    QuotaError, MEANING_PRODUCE_QUOTA,
};

#[test]
fn exercises_cover_thirteen_kinds() {
    assert_eq!(ExerciseKind::ALL.len(), 13);
    let unique: std::collections::BTreeSet<_> = ExerciseKind::ALL.iter().copied().collect();
    assert_eq!(unique.len(), 13);
}

#[test]
fn exercises_group_membership_is_exact() {
    let perception = [
        ExerciseKind::Pretest,
        ExerciseKind::TwoAfc,
        ExerciseKind::Predict,
        ExerciseKind::FixError,
        ExerciseKind::MinimalPair,
        ExerciseKind::Shadow,
    ];
    let interaction = [ExerciseKind::Comprehend, ExerciseKind::RepairRespond];
    let production = [
        ExerciseKind::ReadAloud,
        ExerciseKind::MeaningProduce,
        ExerciseKind::AudioRepeat,
        ExerciseKind::FrameProduce,
        ExerciseKind::ScenarioTask,
    ];
    for kind in perception {
        assert_eq!(kind.group(), ExerciseGroup::Perception, "{}", kind.name());
    }
    for kind in interaction {
        assert_eq!(kind.group(), ExerciseGroup::Interaction, "{}", kind.name());
    }
    for kind in production {
        assert_eq!(kind.group(), ExerciseGroup::Production, "{}", kind.name());
    }
}

#[test]
fn exercises_that_need_real_audio_are_named() {
    assert!(ExerciseKind::Shadow.needs_real_audio());
    assert!(ExerciseKind::TwoAfc.needs_real_audio());
    assert!(!ExerciseKind::Predict.needs_real_audio());
    assert!(!ExerciseKind::MinimalPair.needs_real_audio());
}

#[test]
fn exercises_tone_contrasts_allow_synthetic_audio() {
    assert!(ExerciseKind::MinimalPair.allows_synthetic());
    assert!(ExerciseKind::Predict.allows_synthetic());
    assert!(ExerciseKind::FixError.allows_synthetic());
    assert!(!ExerciseKind::Shadow.allows_synthetic());
}

#[test]
fn exercises_practice_and_test_are_separated() {
    let practice = Modality::practice();
    assert!(!practice.may_grade());
    assert!(practice.show_target);
    let test = Modality::test();
    assert!(test.may_grade());
    assert!(!test.show_target);
    assert!(!test.show_subtitle);
}

#[test]
fn exercises_transfer_changes_carrier_and_hides_support() {
    assert!(is_valid_transfer("word", "frame", &Modality::test()));
    assert!(!is_valid_transfer("word", "word", &Modality::test()));
    assert!(!is_valid_transfer("word", "frame", &Modality::practice()));
}

#[test]
fn exercises_feedback_requires_confirm_or_correct() {
    let bundle = FeedbackBundle {
        messages: vec![Feedback {
            kind: FeedbackKind::Explain,
            focus: "entering".to_owned(),
            evidence: "no glottal stop".to_owned(),
            next_action: "try again".to_owned(),
        }],
        refused: false,
    };
    assert_eq!(bundle.validate(), Err(FeedbackError::NoConfirmOrCorrect));
}

#[test]
fn exercises_feedback_requires_a_next_action() {
    let bundle = FeedbackBundle {
        messages: vec![Feedback {
            kind: FeedbackKind::Correct,
            focus: "contour".to_owned(),
            evidence: "distance 4.0".to_owned(),
            next_action: "   ".to_owned(),
        }],
        refused: false,
    };
    assert!(matches!(
        bundle.validate(),
        Err(FeedbackError::NoNextAction(_))
    ));
}

#[test]
fn exercises_feedback_allows_one_primary_focus() {
    let bundle = FeedbackBundle {
        messages: vec![
            Feedback {
                kind: FeedbackKind::Confirm,
                focus: "entering".to_owned(),
                evidence: "closed coda".to_owned(),
                next_action: "repeat in a word".to_owned(),
            },
            Feedback {
                kind: FeedbackKind::Explain,
                focus: "duration".to_owned(),
                evidence: "ratio 0.5".to_owned(),
                next_action: "keep the ratio".to_owned(),
            },
        ],
        refused: false,
    };
    assert!(matches!(
        bundle.validate(),
        Err(FeedbackError::MultipleFoci(_))
    ));
}

#[test]
fn exercises_feedback_accepts_a_conforming_bundle() {
    let bundle = FeedbackBundle {
        messages: vec![
            Feedback {
                kind: FeedbackKind::Confirm,
                focus: "entering".to_owned(),
                evidence: "closed coda".to_owned(),
                next_action: "repeat once more".to_owned(),
            },
            Feedback {
                kind: FeedbackKind::Explain,
                focus: "entering".to_owned(),
                evidence: "same dimension".to_owned(),
                next_action: "repeat once more".to_owned(),
            },
        ],
        refused: false,
    };
    assert_eq!(bundle.validate(), Ok(()));
    assert_eq!(bundle.primary_focus(), Some("entering"));
}

#[test]
fn exercises_refusal_only_advises_the_environment() {
    let bundle = FeedbackBundle::refusal("move somewhere quiet");
    assert_eq!(bundle.validate(), Ok(()));
    assert!(bundle.refused);
}

#[test]
fn exercises_meaning_produce_quota_is_thirty_percent() {
    assert!((MEANING_PRODUCE_QUOTA - 0.30).abs() < f64::EPSILON);
    let ok = [
        ExerciseKind::MeaningProduce,
        ExerciseKind::ReadAloud,
        ExerciseKind::FrameProduce,
    ];
    assert!(check_meaning_quota(&ok).is_ok());
    let too_low = [
        ExerciseKind::ReadAloud,
        ExerciseKind::AudioRepeat,
        ExerciseKind::FrameProduce,
        ExerciseKind::ScenarioTask,
    ];
    assert!(matches!(
        check_meaning_quota(&too_low),
        Err(QuotaError::BelowQuota { .. })
    ));
    assert_eq!(check_meaning_quota(&[]), Err(QuotaError::NoProduction));
}

#[test]
fn exercises_ladder_has_six_rungs() {
    assert_eq!(LadderRung::ALL.len(), 6);
    assert_eq!(LadderRung::Understand.next(), Some(LadderRung::Perceive));
    assert_eq!(LadderRung::Transfer.next(), None);
    assert_eq!(LadderRung::Transfer.fail_to(), LadderRung::Perceive);
    assert_eq!(LadderRung::Produce.fail_to(), LadderRung::Local);
}

#[test]
fn exercises_rungs_are_assigned() {
    assert_eq!(rung_for(ExerciseKind::Pretest), LadderRung::Understand);
    assert_eq!(rung_for(ExerciseKind::TwoAfc), LadderRung::Perceive);
    assert_eq!(rung_for(ExerciseKind::FixError), LadderRung::Local);
    assert_eq!(rung_for(ExerciseKind::MeaningProduce), LadderRung::Produce);
    assert_eq!(rung_for(ExerciseKind::FrameProduce), LadderRung::Vary);
    assert_eq!(rung_for(ExerciseKind::ScenarioTask), LadderRung::Transfer);
}

#[test]
fn exercises_escalate_after_three_failures() {
    assert_eq!(escalate(2, false, true), Escalation::Continue);
    assert_eq!(escalate(3, false, true), Escalation::BackToPerception);
    assert_eq!(escalate(3, true, true), Escalation::BackToPerception);
    assert_eq!(escalate(3, true, false), Escalation::NeedsHuman);
}
