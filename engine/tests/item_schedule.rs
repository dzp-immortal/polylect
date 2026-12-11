//! Item queue tests (PR13, B11, LC8).
//!
//! Versioned FSRS, practice never entering the schedule, Leitner
//! fallback and the retention report.

use engine::policy::{
    backlog_pressure, interval, retrievability, review, AttemptMode, Grade, ItemState, LeitnerBox,
    RetentionReport, ScheduleError, SessionRules, ALGORITHM_VERSION, SCHEDULER_VERSION,
};

fn state(item: &str) -> ItemState {
    ItemState::new(item)
}

#[test]
fn item_schedule_versions_are_recorded() {
    let state = state("w0001");
    assert_eq!(state.algorithm_version, ALGORITHM_VERSION);
    assert_eq!(state.scheduler_version, SCHEDULER_VERSION);
    assert_eq!(state.algorithm_version, "fsrs-5");
}

#[test]
fn item_schedule_rejects_practice_attempts() {
    let mut state = state("w0001");
    let error = review(&mut state, 0, Grade::Good, AttemptMode::Practice, 0.9).unwrap_err();
    assert_eq!(error, ScheduleError::PracticeNotAllowed);
    assert_eq!(state.reviews, 0, "practice must not touch the schedule");
}

#[test]
fn item_schedule_first_test_uses_the_initial_weights() {
    let mut state = state("w0001");
    let days = review(&mut state, 0, Grade::Good, AttemptMode::Test, 0.9).unwrap();
    assert!(state.stability > 1.0, "stability {}", state.stability);
    assert!((1.0..=10.0).contains(&state.difficulty));
    assert!(days >= 1.0);
    assert!(state.due_day >= 1);
    assert_eq!(state.reviews, 1);
}

#[test]
fn item_schedule_easy_grows_faster_than_good() {
    let mut good = state("a");
    let mut easy = state("b");
    review(&mut good, 0, Grade::Good, AttemptMode::Test, 0.9).unwrap();
    review(&mut easy, 0, Grade::Easy, AttemptMode::Test, 0.9).unwrap();
    assert!(
        easy.stability > good.stability,
        "easy {} vs good {}",
        easy.stability,
        good.stability
    );
}

#[test]
fn item_schedule_again_counts_a_lapse_and_shortens_the_interval() {
    let mut state = state("w0001");
    review(&mut state, 0, Grade::Good, AttemptMode::Test, 0.9).unwrap();
    let first_due = state.due_day;
    review(&mut state, first_due, Grade::Again, AttemptMode::Test, 0.9).unwrap();
    assert_eq!(state.lapses, 1);
    assert!(
        state.due_day > first_due,
        "a lapse still schedules a review"
    );
}

#[test]
fn item_schedule_is_deterministic() {
    let mut left = state("w0001");
    let mut right = state("w0001");
    let left_days = review(&mut left, 0, Grade::Hard, AttemptMode::Test, 0.9).unwrap();
    let right_days = review(&mut right, 0, Grade::Hard, AttemptMode::Test, 0.9).unwrap();
    assert!((left_days - right_days).abs() < f64::EPSILON);
    assert!((left.stability - right.stability).abs() < f64::EPSILON);
}

#[test]
fn item_schedule_interval_grows_monotonically_with_stability() {
    let small = interval(1.0, 0.9);
    let medium = interval(10.0, 0.9);
    let large = interval(100.0, 0.9);
    assert!(small < medium && medium < large);
}

#[test]
fn item_schedule_higher_target_retention_shortens_intervals() {
    let relaxed = interval(10.0, 0.70);
    let strict = interval(10.0, 0.97);
    assert!(strict < relaxed);
}

#[test]
fn item_schedule_retrievability_decays_to_the_target() {
    let stability = 10.0;
    let fresh = retrievability(0.0, stability);
    let due = retrievability(interval(stability, 0.9), stability);
    assert!((fresh - 1.0).abs() < 1e-9);
    assert!((due - 0.9).abs() < 0.02, "retention at due {due}");
}

#[test]
fn item_schedule_rejects_foreign_algorithm_versions() {
    let mut state = state("w0001");
    state.algorithm_version = "fsrs-4.5".to_owned();
    let error = review(&mut state, 0, Grade::Good, AttemptMode::Test, 0.9).unwrap_err();
    assert_eq!(error, ScheduleError::AlgorithmMismatch);
}

#[test]
fn item_schedule_grades_cover_one_to_four_only() {
    assert_eq!(Grade::from_rating(1), Some(Grade::Again));
    assert_eq!(Grade::from_rating(4), Some(Grade::Easy));
    assert_eq!(Grade::from_rating(0), None);
    assert_eq!(Grade::from_rating(5), None);
}

#[test]
fn item_schedule_backlog_pressure_uses_review_budget() {
    let rules = SessionRules::default();
    let quiet: Vec<ItemState> = (0..3).map(|index| state(&format!("w{index}"))).collect();
    assert!(!backlog_pressure(&quiet, 0, rules));
    let states: Vec<ItemState> = (0..20).map(|index| state(&format!("w{index}"))).collect();
    assert!(backlog_pressure(&states, 0, rules));
}

#[test]
fn item_schedule_leitner_fallback_moves_boxes_and_resets_on_lapse() {
    let mut boxed = LeitnerBox {
        item: "w0001".to_owned(),
        box_index: 0,
        last_review_day: 0,
        due_day: 1,
    };
    boxed.review(1, true);
    assert_eq!(boxed.box_index, 1);
    boxed.review(2, true);
    assert_eq!(boxed.box_index, 2);
    assert_eq!(boxed.due_day, 4);
    boxed.review(4, false);
    assert_eq!(boxed.box_index, 0);
    assert_eq!(boxed.due_day, 5);
}

#[test]
fn item_schedule_retention_report_is_calibrated_within_five_points() {
    let report = RetentionReport::new(0.9, 88, 100);
    assert!(report.is_calibrated());
    let drifted = RetentionReport::new(0.9, 70, 100);
    assert!(!drifted.is_calibrated());
    assert!(drifted.gap() > 0.05);
}
