//! Distance and diagnosis tests (PR10, HC-3, HC-1).
//!
//! DTW is binary-only; point diagnosis carries position and direction;
//! short-board aggregation never averages; the primary follows the
//! priority table; the code enum has exactly seven values.

use engine::scoring::{
    aggregate, binary_match, dtw_distance, pick_primary, point_diagnosis, DiagnosisCode, Dimension,
    Direction, DistanceError,
};

fn dim(name: &'static str, score: Option<f64>, code: DiagnosisCode) -> Dimension {
    Dimension {
        name,
        score,
        diagnosis: code,
    }
}

#[test]
fn scoring_code_enum_is_exactly_seven() {
    assert_eq!(DiagnosisCode::ALL.len(), 7);
    let unique: std::collections::BTreeSet<_> = DiagnosisCode::ALL.iter().copied().collect();
    assert_eq!(unique.len(), 7);
}

#[test]
fn scoring_dtw_identical_curves_are_zero() {
    let curve = [0.0, 1.0, 2.0, 1.0];
    assert!((dtw_distance(&curve, &curve).unwrap()).abs() < 1e-12);
}

#[test]
fn scoring_dtw_is_time_shift_tolerant() {
    let observed = [0.0, 1.0, 2.0, 3.0, 2.0, 1.0];
    let expected = [0.0, 0.0, 1.0, 2.0, 3.0, 2.0, 1.0, 1.0];
    let same = dtw_distance(&observed, &expected).unwrap();
    let different = dtw_distance(&observed, &[3.0, 2.0, 1.0, 0.0, -1.0, -2.0]).unwrap();
    assert!(same < different, "same {same} vs different {different}");
}

#[test]
fn scoring_dtw_returns_bool_only() {
    // The public binary API's output type is bool; this compiles as proof.
    let decision: bool = binary_match(&[0.0, 1.0], &[0.0, 1.0], 1.0);
    assert!(decision);
    let rejected: bool = binary_match(&[0.0, 1.0], &[5.0, 6.0], 1.0);
    assert!(!rejected);
}

#[test]
fn scoring_dtw_rejects_empty_curve() {
    assert_eq!(dtw_distance(&[], &[0.0]), Err(DistanceError::EmptyCurve));
}

#[test]
fn scoring_point_diagnosis_reports_position_and_direction() {
    let expected = [0.0, 0.0, 1.0, 1.0];
    let observed = [1.0, 2.0, 1.0, 1.0];
    let points = point_diagnosis(&observed, &expected, 2).unwrap();
    assert_eq!(points.len(), 2);
    assert_eq!(points[0].position, 0);
    assert_eq!(points[0].direction, Direction::Higher);
    assert!(points[0].magnitude >= 1.0);
    assert_eq!(points[1].position, 1);
    assert_eq!(points[1].direction, Direction::None);
    assert!(points[1].magnitude < 0.5);
}

#[test]
fn scoring_point_diagnosis_lower_direction() {
    let points = point_diagnosis(&[-2.0, -2.0], &[0.0, 0.0], 1).unwrap();
    assert_eq!(points[0].direction, Direction::Lower);
}

#[test]
fn scoring_point_diagnosis_rejects_wrong_length() {
    assert_eq!(
        point_diagnosis(&[0.0, 1.0], &[0.0], 1),
        Err(DistanceError::CurveLength {
            syllables: 1,
            points: 1
        })
    );
    assert_eq!(
        point_diagnosis(&[0.0], &[0.0], 0),
        Err(DistanceError::ZeroSyllables)
    );
}

#[test]
fn scoring_short_board_picks_the_weakest() {
    let dimensions = [
        dim("contour", Some(0.9), DiagnosisCode::ToneContourWrong),
        dim("register", Some(0.4), DiagnosisCode::ToneRegisterWrong),
        dim("timing", Some(0.8), DiagnosisCode::ToneTimingWrong),
    ];
    let result = aggregate(&dimensions);
    assert!(result.evaluated);
    assert_eq!(result.primary, DiagnosisCode::ToneRegisterWrong);
    assert_eq!(result.weakest, Some("register"));
    assert_eq!(result.not_evaluated.len(), 0);
}

#[test]
fn scoring_short_board_does_not_average() {
    // Three perfect dimensions cannot lift one failing dimension.
    let dimensions = [
        dim("contour", Some(1.0), DiagnosisCode::ToneContourWrong),
        dim("register", Some(1.0), DiagnosisCode::ToneRegisterWrong),
        dim("timing", Some(1.0), DiagnosisCode::ToneTimingWrong),
        dim("voicing", Some(0.2), DiagnosisCode::VoicingWrong),
    ];
    let result = aggregate(&dimensions);
    assert_eq!(result.primary, DiagnosisCode::VoicingWrong);
}

#[test]
fn scoring_not_evaluated_refuses_whole_item() {
    let dimensions = [
        dim("contour", Some(0.1), DiagnosisCode::ToneContourWrong),
        dim("voicing", None, DiagnosisCode::VoicingWrong),
    ];
    let result = aggregate(&dimensions);
    assert!(!result.evaluated);
    assert_eq!(result.primary, DiagnosisCode::NotEvaluable);
    assert_eq!(result.not_evaluated, vec!["voicing"]);
    assert_eq!(result.secondary.len(), 0);
}

#[test]
fn scoring_all_pass_has_no_triggered_code() {
    let dimensions = [
        dim("contour", Some(1.0), DiagnosisCode::ToneContourWrong),
        dim("register", Some(1.0), DiagnosisCode::ToneRegisterWrong),
    ];
    let result = aggregate(&dimensions);
    assert!(result.evaluated);
    assert_eq!(result.weakest, None);
    assert_eq!(result.secondary.len(), 0);
}

#[test]
fn scoring_primary_follows_the_priority_table() {
    // EnteringMissing outranks DurationWrong outranks VoicingWrong,
    // regardless of argument order.
    let candidates = [
        DiagnosisCode::VoicingWrong,
        DiagnosisCode::DurationWrong,
        DiagnosisCode::EnteringMissing,
    ];
    assert_eq!(
        pick_primary(&candidates),
        Some(DiagnosisCode::EnteringMissing)
    );
    let reversed = [
        DiagnosisCode::EnteringMissing,
        DiagnosisCode::DurationWrong,
        DiagnosisCode::VoicingWrong,
    ];
    assert_eq!(
        pick_primary(&reversed),
        Some(DiagnosisCode::EnteringMissing)
    );
    assert_eq!(pick_primary(&[]), None);
}

#[test]
fn scoring_secondary_is_priority_sorted() {
    let dimensions = [
        dim("contour", Some(0.1), DiagnosisCode::ToneContourWrong),
        dim("register", Some(0.2), DiagnosisCode::ToneRegisterWrong),
        dim("voicing", Some(0.3), DiagnosisCode::VoicingWrong),
    ];
    let result = aggregate(&dimensions);
    assert_eq!(result.primary, DiagnosisCode::ToneContourWrong);
    // VoicingWrong (priority 3) must come before ToneRegisterWrong (4).
    assert_eq!(
        result.secondary,
        vec![
            DiagnosisCode::VoicingWrong,
            DiagnosisCode::ToneRegisterWrong
        ]
    );
}

#[test]
fn scoring_tie_breaks_by_priority() {
    let dimensions = [
        dim("timing", Some(0.5), DiagnosisCode::ToneTimingWrong),
        dim("entering", Some(0.5), DiagnosisCode::EnteringMissing),
    ];
    let result = aggregate(&dimensions);
    assert_eq!(result.primary, DiagnosisCode::EnteringMissing);
}

#[test]
fn scoring_codes_display_their_names() {
    assert_eq!(
        DiagnosisCode::EnteringMissing.to_string(),
        "EnteringMissing"
    );
    assert_eq!(DiagnosisCode::NotEvaluable.to_string(), "NotEvaluable");
}
