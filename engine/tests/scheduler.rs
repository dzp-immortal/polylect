//! Skill queue tests (PR13, B11, B12, LC8, LC9).
//!
//! Successive relearning with explicit Day 1/3/7 checks, a 30-day spot
//! check, coverage fairness, deterministic priority and the session
//! rules from B12.

use engine::policy::{
    coverage_starved, fatigue_guard, milestone, plan_placement, plan_skills, priority,
    record_attempt, relearning_due, review_plan, AttemptBudget, AttemptMode, BaselineAttempt,
    PlacementState, ReviewPlan, SessionRules, SkillReason, SkillState,
};

fn state(skill: &str) -> SkillState {
    SkillState::new(skill)
}

#[test]
fn scheduler_session_rules_match_the_registered_parameters() {
    let rules = SessionRules::default();
    assert!((rules.max_minutes - 15.0).abs() < f64::EPSILON);
    assert_eq!(rules.max_attempts, 40);
    assert!((rules.max_review_minutes - 3.0).abs() < f64::EPSILON);
    assert_eq!(rules.new_words_per_day, 5);
    assert!((rules.new_frames_per_week - 2.5).abs() < f64::EPSILON);
    assert_eq!(rules.max_new_skills_per_week, 2);
    assert_eq!(rules.max_attempts_per_item, 3);
}

#[test]
fn scheduler_grades_after_day_one_three_and_seven() {
    let mut skill = state("tone:YinPing:single");
    assert!(!record_attempt(&mut skill, 0, 0, true).graduated);
    assert_eq!(skill.next_due_day, 1);
    assert!(!record_attempt(&mut skill, 1, 1, true).graduated);
    assert_eq!(skill.next_due_day, 3);
    assert!(!record_attempt(&mut skill, 3, 2, true).graduated);
    assert_eq!(skill.next_due_day, 7);
    let step = record_attempt(&mut skill, 7, 3, true);
    assert!(step.graduated, "Day 7 pass graduates the skill");
    assert!(!step.spot_check);
    assert_eq!(skill.next_due_day, 37, "30-day spot check");
}

#[test]
fn scheduler_failure_resets_to_day_zero() {
    let mut skill = state("tone:YinPing:single");
    record_attempt(&mut skill, 0, 0, true);
    record_attempt(&mut skill, 1, 1, true);
    assert_eq!(skill.interval_index, 2);
    record_attempt(&mut skill, 3, 2, false);
    assert_eq!(skill.interval_index, 0);
    assert_eq!(skill.next_due_day, 4);
    assert!(!skill.graduated);
}

#[test]
fn scheduler_spot_check_failure_revokes_graduation() {
    let mut skill = state("tone:YinPing:single");
    for (day, session) in [(0, 0), (1, 1), (3, 2), (7, 3)] {
        record_attempt(&mut skill, day, session, true);
    }
    assert!(skill.graduated);
    assert!(!skill.is_spot_check_due(30));
    assert!(skill.is_spot_check_due(37));
    let step = record_attempt(&mut skill, 37, 4, false);
    assert!(step.spot_check);
    assert!(!skill.graduated);
    assert_eq!(skill.next_due_day, 38);
}

#[test]
fn scheduler_three_failures_fall_back_to_perception() {
    let mut skill = state("tone:YangRu:second");
    assert!(!record_attempt(&mut skill, 0, 0, false).needs_perception);
    assert!(!record_attempt(&mut skill, 0, 0, false).needs_perception);
    assert!(record_attempt(&mut skill, 0, 0, false).needs_perception);
}

#[test]
fn scheduler_per_item_cap_is_three_per_session() {
    let rules = SessionRules::default();
    let mut budget = AttemptBudget::new(rules);
    assert!(budget.try_attempt("w0001"));
    assert!(budget.try_attempt("w0001"));
    assert!(budget.try_attempt("w0001"));
    assert!(!budget.try_attempt("w0001"), "fourth attempt in a session");
    assert!(budget.try_attempt("w0002"), "other items unaffected");
}

#[test]
fn scheduler_session_cap_is_forty() {
    let rules = SessionRules::default();
    let mut budget = AttemptBudget::new(rules);
    for index in 0..40 {
        assert!(budget.try_attempt(&format!("w{index:04}")));
    }
    assert!(!budget.try_attempt("late"), "circuit breaker at 40");
    assert_eq!(budget.total(), 40);
}

#[test]
fn scheduler_relearning_due_decays_overdue_pressure() {
    let mut skill = state("tone:YinPing:single");
    skill.next_due_day = 5;
    assert!(relearning_due(&skill, 4).abs() < f64::EPSILON);
    let on_time = relearning_due(&skill, 5);
    let late = relearning_due(&skill, 20);
    assert!((on_time - 1.0).abs() < f64::EPSILON);
    assert!(late < on_time && late > 0.0);
}

#[test]
fn scheduler_coverage_window_is_five_sessions() {
    let mut skill = state("final:aq");
    assert!(coverage_starved(&skill, 0), "never seen counts as starved");
    skill.last_seen_session = Some(3);
    assert!(!coverage_starved(&skill, 7));
    assert!(coverage_starved(&skill, 8));
}

#[test]
fn scheduler_priority_boosts_starved_skills() {
    let mut fresh = state("a");
    fresh.last_seen_session = Some(8);
    fresh.mastery = 0.9;
    let mut starved = state("b");
    starved.last_seen_session = None;
    starved.mastery = 0.9;
    let fresh_score = priority(&fresh, 10, 10, 0.0);
    let starved_score = priority(&starved, 10, 10, 0.0);
    assert!(
        starved_score > fresh_score + 0.2,
        "coverage boost must be observable: {starved_score} vs {fresh_score}"
    );
}

#[test]
fn scheduler_priority_weights_are_registered() {
    let mut skill = state("a");
    skill.mastery = 0.0;
    skill.next_due_day = 0;
    skill.last_seen_session = Some(0);
    // At day 0 with zero mastery, no calibration error and no coverage
    // boost the score is 0.55 + 0.12 = 0.67.
    let score = priority(&skill, 0, 0, 0.0);
    assert!((score - 0.67).abs() < 1e-9, "score {score}");
}

#[test]
fn scheduler_plan_lists_due_skills_first() {
    let mut due = state("b-due");
    due.next_due_day = 1;
    let mut later = state("a-later");
    later.next_due_day = 9;
    later.last_seen_session = Some(5);
    let planned = plan_skills(&[later, due], 5, 5, 4);
    assert_eq!(planned[0].skill, "b-due");
    assert_eq!(planned[0].reason, SkillReason::Due);
}

#[test]
fn scheduler_plan_includes_starved_skills_as_exploration() {
    let mut sleepy = state("sleepy");
    sleepy.last_seen_session = Some(0);
    sleepy.next_due_day = 99;
    sleepy.mastery = 0.95;
    let planned = plan_skills(&[sleepy], 2, 6, 4);
    assert!(planned
        .iter()
        .any(|entry| entry.skill == "sleepy" && entry.reason == SkillReason::Exploration));
}

#[test]
fn scheduler_plan_is_deterministic_and_capped() {
    let skills: Vec<SkillState> = (0..10)
        .map(|index| {
            let mut skill = state(&format!("s{index}"));
            skill.last_seen_session = None;
            skill
        })
        .collect();
    let first = plan_skills(&skills, 0, 0, 3);
    let second = plan_skills(&skills, 0, 0, 3);
    assert_eq!(first, second);
    assert_eq!(first.len(), 3);
}

#[test]
fn scheduler_review_plan_stops_new_content_when_over_budget() {
    let rules = SessionRules::default();
    assert_eq!(review_plan(2.5, rules), ReviewPlan::Continue);
    assert_eq!(review_plan(3.5, rules), ReviewPlan::StopNewContent);
}

#[test]
fn scheduler_milestones_match_lc9() {
    let four = milestone(4).expect("4-week milestone");
    assert_eq!(
        (four.new_words, four.new_frames, four.scenarios),
        (100, 10, 3)
    );
    let eight = milestone(8).expect("8-week milestone");
    assert_eq!(
        (eight.new_words, eight.new_frames, eight.scenarios),
        (200, 20, 6)
    );
    assert!(milestone(6).is_none());
}

#[test]
fn scheduler_placement_only_uses_attempts() {
    let targets = vec![
        "tone:YinPing".to_owned(),
        "word:w1".to_owned(),
        "scene:sc1".to_owned(),
    ];
    let attempts = vec![
        BaselineAttempt {
            target: "tone:YinPing".to_owned(),
            passed: true,
            mode: AttemptMode::Test,
        },
        BaselineAttempt {
            target: "word:w1".to_owned(),
            passed: false,
            mode: AttemptMode::Test,
        },
    ];
    let placement = plan_placement(&targets, &attempts);
    assert_eq!(placement.test_out, vec!["tone:YinPing".to_owned()]);
    assert_eq!(placement.practice, vec!["word:w1".to_owned()]);
    assert_eq!(placement.unseen, vec!["scene:sc1".to_owned()]);
}

#[test]
fn scheduler_practice_attempts_do_not_place() {
    let targets = vec!["word:w1".to_owned()];
    let attempts = vec![BaselineAttempt {
        target: "word:w1".to_owned(),
        passed: true,
        mode: AttemptMode::Practice,
    }];
    let placement = plan_placement(&targets, &attempts);
    assert_eq!(placement.test_out, Vec::<String>::new());
    assert_eq!(
        placement.unseen, targets,
        "practice is not placement evidence"
    );
}

#[test]
fn scheduler_failed_retention_check_revokes_test_out() {
    let mut placement = PlacementState {
        test_out: vec!["tone:YinPing".to_owned()],
        practice: Vec::new(),
        unseen: Vec::new(),
    };
    engine::policy::apply_retention_check(&mut placement, "tone:YinPing", true);
    assert_eq!(placement.test_out.len(), 1);
    engine::policy::apply_retention_check(&mut placement, "tone:YinPing", false);
    assert_eq!(placement.test_out, Vec::<String>::new());
    assert_eq!(placement.practice, vec!["tone:YinPing".to_owned()]);
}

#[test]
fn scheduler_fatigue_guard_fires_on_five_drops() {
    assert!(!fatigue_guard(&[1.0, 1.0, 1.0]));
    assert!(!fatigue_guard(&[0.9, 0.9, 0.9, 0.9, 0.9]));
    assert!(fatigue_guard(&[1.0, 0.95, 0.9, 0.85, 0.75]));
}

#[test]
fn scheduler_new_content_quota_is_not_a_daily_target() {
    let rules = SessionRules::default();
    assert_eq!(rules.new_words_per_day, 5);
    assert!(
        rules.max_attempts > rules.new_words_per_day * 4,
        "40 attempts is a breaker, not 5-word pacing"
    );
}

#[test]
fn scheduler_simulation_is_deterministic_for_a_seed() {
    use engine::policy::{run, SimulationConfig};
    let config = SimulationConfig {
        sessions: 120,
        ..SimulationConfig::default()
    };
    let left = run(&config);
    let right = run(&config);
    assert_eq!(left.sessions, right.sessions);
    assert_eq!(left.words_introduced, right.words_introduced);
}

#[test]
fn scheduler_simulation_has_early_efficiency_and_tail() {
    use engine::policy::{run, SimulationConfig};
    let config = SimulationConfig::default();
    let report = run(&config);
    assert_eq!(report.sessions.len(), 1000);
    for session in [20_u32, 40] {
        let record = report.at(session).expect("session record");
        assert!(record.attempts > 0, "session {session} did nothing");
        assert!(record.minutes > 0.0);
    }
    assert!(
        report.words_introduced >= 100,
        "words {}",
        report.words_introduced
    );
    let slope = report.tail_slope(200);
    assert!(slope.abs() < 0.001, "tail slope {slope}");
    assert!(report.tail_stddev(200) < 0.02);
}
