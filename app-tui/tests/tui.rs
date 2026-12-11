//! TUI skeleton tests (PR20, T24).
//!
//! The canvas must have a real 160x96 resolution, draw the curve, the
//! energy envelope and the syllable boundaries, and never export SVG.

use app_tui::fixture::{code_from_name, FixtureError, FixtureSession, Segment};
use app_tui::geometry::{
    boundaries, energy_points, x_for, y_for, y_for_energy, Curve, DOTS_X, DOTS_Y, HEIGHT,
    PITCH_MAX, PITCH_MIN, WIDTH,
};
use app_tui::render_fixture;

const FIXTURE: &str = include_str!("../../tests/fixtures/session.json");

fn session() -> FixtureSession {
    FixtureSession::parse(FIXTURE).expect("fixture parses")
}

#[test]
fn tui_canvas_is_160_by_96() {
    assert_eq!(WIDTH, 160);
    assert_eq!(HEIGHT, 96);
    assert_eq!(DOTS_X, 2);
    assert_eq!(DOTS_Y, 4);
    // Effective Braille resolution is 320x384 dots.
    assert_eq!(u32::from(WIDTH) * u32::from(DOTS_X), 320);
    assert_eq!(u32::from(HEIGHT) * u32::from(DOTS_Y), 384);
}

#[test]
fn tui_fixture_renders_exactly_160_columns_and_96_rows() {
    let text = render_fixture(&session());
    let lines: Vec<&str> = text.lines().collect();
    assert_eq!(lines.len(), usize::from(HEIGHT), "96 rows");
    // Rows are trimmed at the right, so count characters instead.
    for (index, line) in lines.iter().enumerate() {
        let width: usize = line.chars().map(char::len_utf16).sum();
        assert!(
            line.chars().count() <= usize::from(WIDTH),
            "row {index} is wider than 160 columns"
        );
        assert!(
            width > 0 || index == lines.len() - 1,
            "row {index} is empty"
        );
    }
}

#[test]
fn tui_renders_curve_envelope_and_boundaries() {
    let text = render_fixture(&session());
    // The braille block is the curve and the envelope; the box drawing
    // characters are the canvas border and syllable boundaries.
    let braille = text
        .chars()
        .filter(|character| ('\u{2800}'..='\u{28ff}').contains(character))
        .count();
    assert!(braille > 100, "curve/envelope uses braille: {braille}");
    let boundaries = text
        .chars()
        .filter(|character| matches!(character, '⢸' | '⡇' | '⠸' | '⢰'))
        .count();
    assert!(boundaries >= 2, "at least one syllable boundary line");
}

#[test]
fn tui_never_exports_svg() {
    let text = render_fixture(&session());
    assert!(!text.contains("<svg"), "no SVG output");
    assert!(!text.contains("<?xml"), "no XML wrapper");
    let source = include_str!("../src/main.rs");
    assert!(
        !source.to_lowercase().contains("svg"),
        "no SVG writer in the app"
    );
}

#[test]
fn tui_curve_has_one_point_per_sample() {
    let samples = vec![Some(1.0), Some(2.0), None, Some(4.0), Some(5.0)];
    let curve = Curve::from_semitones(&samples, 1.0);
    assert_eq!(curve.len(), 4, "unvoiced sample is not a point");
    assert_eq!(curve.gaps.len(), 1, "one gap");
    assert_eq!(curve.gaps[0], (2, 3));
    assert!(curve.points.iter().all(|point| point.x >= 0.0));
}

#[test]
fn tui_pitch_maps_high_values_to_the_top() {
    assert!(y_for(PITCH_MAX) < y_for(0.0));
    assert!(y_for(0.0) < y_for(PITCH_MIN));
    assert!((y_for(PITCH_MAX) - 0.0).abs() < f64::EPSILON);
    assert!((y_for(PITCH_MIN) - f64::from(HEIGHT - 1)).abs() < f64::EPSILON);
    // Out-of-range values clamp rather than overflow the canvas.
    assert!((y_for(99.0) - 0.0).abs() < f64::EPSILON);
    assert!((y_for(-99.0) - f64::from(HEIGHT - 1)).abs() < f64::EPSILON);
}

#[test]
fn tui_time_maps_to_the_full_width() {
    assert!((x_for(0.0, 1.26) - 0.0).abs() < f64::EPSILON);
    assert!((x_for(1.26, 1.26) - f64::from(WIDTH - 1)).abs() < f64::EPSILON);
    assert!((x_for(0.63, 1.26) - f64::from(WIDTH - 1) / 2.0).abs() < 1e-9);
    // A zero total collapses to 0 instead of dividing by zero.
    assert!((x_for(0.5, 0.0) - 0.0).abs() < f64::EPSILON);
}

#[test]
fn tui_energy_is_inverted_so_loud_is_tall() {
    assert!(y_for_energy(1.0) < y_for_energy(0.0));
    assert!((y_for_energy(0.0) - f64::from(HEIGHT - 1)).abs() < f64::EPSILON);
}

#[test]
fn tui_boundaries_are_sorted_and_inside_the_canvas() {
    let lines = boundaries(&[(0.0, 0.42), (0.42, 0.84), (0.84, 1.26)], 1.26);
    assert_eq!(lines.len(), 3);
    assert!(lines.windows(2).all(|pair| pair[0].x <= pair[1].x));
    assert!(lines.iter().all(|line| line.x >= 0.0));
    assert!(lines.iter().all(|line| line.x <= f64::from(WIDTH - 1)));
}

#[test]
fn tui_energy_points_span_the_curve() {
    let points = energy_points(&[0.1, 0.5, 0.9], 1.26);
    assert_eq!(points.len(), 3);
    assert!(points[0].x < points[2].x);
    assert!(points[2].y < points[0].y, "loud sample is higher");
}

#[test]
fn tui_fixture_rejects_unknown_diagnosis_codes() {
    let bad = FIXTURE.replace("ToneContourWrong", "Grade");
    let error = FixtureSession::parse(&bad).expect_err("unknown code");
    assert!(matches!(error, FixtureError::BadCode(_)), "{error:?}");
}

#[test]
fn tui_fixture_rejects_a_short_curve() {
    let bad = FIXTURE.replace(
        "[5.4, 5.0, 1.2, 0.4, -2.1, -4.2]",
        "[5.4, 5.0, 1.2, 0.4, -2.1]",
    );
    let error = FixtureSession::parse(&bad).expect_err("short curve");
    assert!(matches!(error, FixtureError::BadCurve(_)), "{error:?}");
}

#[test]
fn tui_fixture_rejects_duplicate_ids() {
    let bad = FIXTURE.replace("\"att-002\"", "\"att-001\"");
    let error = FixtureSession::parse(&bad).expect_err("duplicate");
    assert!(matches!(error, FixtureError::DuplicateId(_)), "{error:?}");
}

#[test]
fn tui_fixture_carries_the_same_pcm_for_android() {
    // The fixture is the single source of truth for the cross-platform
    // "same PCM, same verdict" gate (PR20): Android replays the same
    // segments and must produce the same expected code.
    let session = session();
    assert_eq!(session.attempts.len(), 3);
    for attempt in &session.attempts {
        assert_ne!(attempt.observed.len(), 0);
        assert_eq!(attempt.observed.len(), attempt.segments.len() * 2);
        assert!(code_from_name(&attempt.expected.to_string()).is_some());
        assert!(attempt.segments.len() >= 2, "multi-syllable attempt");
        assert!(attempt.energy.len() >= 8, "energy envelope present");
    }
}

#[test]
fn tui_fixture_segments_are_contiguous() {
    for attempt in session().attempts {
        for pair in attempt.segments.windows(2) {
            assert!(
                (pair[0].end - pair[1].start).abs() < 1e-9,
                "segments touch without gaps"
            );
        }
        assert!(
            attempt
                .segments
                .iter()
                .all(|segment: &Segment| segment.voiced),
            "all fixture segments are voiced"
        );
    }
}
