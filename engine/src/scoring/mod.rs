//! Scoring: distance, diagnosis and scheduling.

pub mod diagnose;
pub mod distance;

pub use diagnose::{aggregate, pick_primary, Aggregate, DiagnosisCode, Dimension};
pub use distance::{
    binary_match, dtw_distance, point_diagnosis, Direction, DistanceError, PointDiagnosis,
};
