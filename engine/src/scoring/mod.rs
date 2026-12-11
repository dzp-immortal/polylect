//! Scoring: distance, diagnosis and scheduling.

pub mod diagnose;
pub mod diagnosis_table;
pub mod distance;
pub mod duration;
pub mod eval_sets;
pub mod perturbation;

pub use diagnose::{aggregate, pick_primary, Aggregate, DiagnosisCode, Dimension};
pub use diagnosis_table::{
    decide, matches as decision_matches, refusal_label, Decision, Evidence, SkillKind, Thresholds,
};
pub use distance::{
    binary_match, dtw_distance, point_diagnosis, Direction, DistanceError, PointDiagnosis,
};
pub use duration::{
    from_inventory, DurationError, DurationModel, DurationVerdict, ToneClass, DURATION_TOLERANCE,
    ENTERING_MAX_RATIO, ENTERING_MIN_RATIO, ENTERING_TARGET, LOOSE_DURATION, TONE_COUNT,
};
pub use eval_sets::{expected_for, EvalSample, EvalSetError, EvalSets, Split};
pub use perturbation::{score_set, PerturbationReport, SampleVerdict, ScoreThresholds};
