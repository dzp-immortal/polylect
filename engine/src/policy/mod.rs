//! Learning policy: scheduling, mastery, exercises and feedback.

pub mod exercises;
pub mod item_schedule;
pub mod meaning_produce;
pub mod remediation;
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
pub use meaning_produce::{
    audit, image_task, meaning_task, read_aloud_task, scheduler_cue_strength, CueType,
    ProductionTask, QuotaAudit, ReceptiveEvidence, RepairEvidence, TaskPurpose,
};
pub use remediation::{
    chain_ends_on_new_carrier, coverage_ok, practice_chain, remediation, ChainStep, Intervention,
    Remediation, Retest, RetestOutcome,
};
pub use scheduler::{
    apply_retention_check, coverage_starved, fatigue_guard, milestone, plan_placement, plan_skills,
    priority, record_attempt, relearning_due, review_plan, AttemptBudget, AttemptMode,
    BaselineAttempt, Milestone, PlacementState, PlannedSkill, RelearningStep, ReviewPlan,
    SessionRules, SkillReason, SkillState,
};
pub use simulate::{run, ItemKind, Rng, SessionRecord, SimulationConfig, SimulationReport};
