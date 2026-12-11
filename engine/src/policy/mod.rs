//! Learning policy: scheduling, mastery, exercises and feedback.

pub mod exercises;
pub mod item_schedule;
pub mod scheduler;
pub mod simulate;

pub use exercises::{
    check_meaning_quota, escalate, is_valid_transfer, rung_for, Escalation, ExerciseGroup,
    ExerciseKind, Feedback, FeedbackBundle, FeedbackError, FeedbackKind, LadderRung, Modality,
    QuotaError, MEANING_PRODUCE_QUOTA,
};
pub use item_schedule::{
    backlog_pressure, interval, retrievability, review, Grade, ItemState, LeitnerBox,
    RetentionReport, ScheduleError, ALGORITHM_VERSION, DESIRED_RETENTION, SCHEDULER_VERSION,
};
pub use scheduler::{
    apply_retention_check, coverage_starved, fatigue_guard, milestone, plan_placement, plan_skills,
    priority, record_attempt, relearning_due, review_plan, AttemptBudget, AttemptMode,
    BaselineAttempt, Milestone, PlacementState, PlannedSkill, RelearningStep, ReviewPlan,
    SessionRules, SkillReason, SkillState,
};
pub use simulate::{run, ItemKind, Rng, SessionRecord, SimulationConfig, SimulationReport};
