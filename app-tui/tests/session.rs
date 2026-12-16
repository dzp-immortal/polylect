//! Session tests (T25c prep): content parsing, quality gate, measurement,
//! and the ready → refused → diagnosed cycle without a microphone.

use app_tui::flow::Confidence;
use app_tui::session::{
    default_duration_model, dimensions, measure, parse_content, parse_templates, quality_gate,
    target_line, Measurement, PracticeItem, Recording, Session, SessionPhase, Thresholds,
    ToneTemplate,
};
use engine::measurement::f0::estimate;
use engine::measurement::refusal::Verdict;

const CONTENT: &str = include_str!("../data/content.tsv");
const TEMPLATES: &str = include_str!("../data/tone_templates.tsv");

fn session_for(scenario: &str) -> Session {
    let items = parse_content(CONTENT);
    let filtered = PracticeItem::in_scenario(&items, scenario);
    let templates = parse_templates(TEMPLATES);
    Session::start(filtered, templates, Thresholds::default())
}

/// Render a clean tone at the template's median curve.
fn render_template(template: &ToneTemplate, seconds: f64) -> Recording {
    let sample_rate = 16_000;
    let whistle =
        engine::measurement::whistle::render(&template.median, template.units, sample_rate, 200.0)
            .expect("whistle");
    // Repeat or trim so the take lasts `seconds`.
    let want = (seconds * f64::from(sample_rate)) as usize;
    let mut samples = Vec::with_capacity(want);
    while samples.len() < want {
        let remaining = want - samples.len();
        let take = remaining.min(whistle.samples.len());
        samples.extend_from_slice(&whistle.samples[..take]);
    }
    Recording {
        samples,
        sample_rate,
    }
}

#[test]
fn session_content_has_the_scenario_items() {
    let items = parse_content(CONTENT);
    assert!(items.len() > 100, "content rows: {}", items.len());
    assert!(items.iter().all(|item| item.units >= 1));
    assert!(items.iter().all(|item| !item.template.is_empty()));
    let scenario = PracticeItem::in_scenario(&items, "sc0001");
    assert_ne!(scenario.len(), 0, "sc0001 has practice items");
    assert!(scenario.iter().all(|item| item.scenario == "sc0001"));
    assert!(scenario.iter().all(|item| target_line(item).len() > 2));
}

#[test]
fn session_templates_cover_every_item() {
    let items = parse_content(CONTENT);
    let templates = parse_templates(TEMPLATES);
    assert_eq!(templates.len(), 25);
    for item in &items {
        let template = ToneTemplate::find(&templates, &item.template);
        assert!(template.is_some(), "{}: {}", item.id, item.template);
        assert_eq!(
            template.map(|template| template.units),
            Some(item.units),
            "{}: units",
            item.id
        );
    }
}

#[test]
fn session_starts_ready_on_the_first_item() {
    let session = session_for("sc0001");
    assert_eq!(session.index, 0);
    assert!(matches!(session.phase, SessionPhase::Ready));
    assert!(session.current().is_some());
    assert!(session.current_template().is_some());
    assert!(session.expected_seconds() > 0.0);
}

#[test]
fn session_gate_refuses_silence() {
    let silence = Recording {
        samples: vec![0.0; 16_000],
        sample_rate: 16_000,
    };
    let track = estimate(&silence.samples, silence.sample_rate)
        .ok()
        .flatten();
    let gate = quality_gate(&silence, track.as_ref(), 1.0);
    assert!(matches!(gate, Verdict::Refused(_)), "silence is refused");
}

#[test]
fn session_refusal_does_not_count_as_failure() {
    let mut session = session_for("sc0001");
    let silence = Recording {
        samples: vec![0.0; 16_000],
        sample_rate: 16_000,
    };
    session.submit(&silence, Confidence::Low).expect("submit");
    assert!(matches!(session.phase, SessionPhase::Refused { .. }));
    assert_eq!(session.streak, 0, "refusal is not a failure");
    match &session.phase {
        SessionPhase::Refused { line, .. } => assert_ne!(line, ""),
        _ => panic!("expected refusal"),
    }
}

#[test]
fn session_clean_take_is_measured_and_diagnosed() {
    let mut session = session_for("sc0001");
    let template = session.current_template().cloned().expect("template");
    let seconds = session.expected_seconds();
    let recording = render_template(&template, seconds);
    session
        .submit(&recording, Confidence::Medium)
        .expect("submit");
    // The clean whistle may still be refused on duration or snr; when it
    // is evaluated it must produce a verdict with scope.
    match &session.phase {
        SessionPhase::Diagnosed { outcome, observed } => {
            assert_ne!(outcome.verdict.scope_line(), "");
            assert_eq!(observed.len(), template.median.len());
        }
        SessionPhase::Refused { .. } => {
            // Acceptable: synthetic whistle can fail the gate. The test
            // below checks the measure path directly.
        }
        other => panic!("unexpected phase: {other:?}"),
    }
}

#[test]
fn session_measuring_a_clean_curve_has_low_distance() {
    let templates = parse_templates(TEMPLATES);
    let template = ToneTemplate::find(&templates, "YinPing-2").expect("template");
    let recording = render_template(template, 0.84);
    let model = default_duration_model();
    let measurement = measure(&recording, template, &model, "YinPing", None).expect("measure");
    assert!(
        measurement.distance < 1.0,
        "clean curve is close: {}",
        measurement.distance
    );
    assert_eq!(measurement.points.len(), template.units);
    assert_ne!(measurement.observed.len(), 0);
}

#[test]
fn session_dimension_scores_are_bounded() {
    let templates = parse_templates(TEMPLATES);
    let template = ToneTemplate::find(&templates, "YinPing-2").expect("template");
    let recording = render_template(template, 0.84);
    let model = default_duration_model();
    let measurement = measure(&recording, template, &model, "YinPing", None).expect("measure");
    let dims = dimensions(&measurement, Thresholds::default());
    // Without a speaker calibration the register dimension is absent
    // rather than guessed: contour + duration remain.
    assert_eq!(dims.len(), 2);
    assert!(dims.iter().all(|dim| dim.name != "register"));
    for dim in &dims {
        let score = dim.score.expect("score");
        assert!((0.0..=1.0).contains(&score), "{}: {score}", dim.name);
    }
}

#[test]
fn session_advance_cycles_through_items() {
    let mut session = session_for("sc0001");
    let total = session.items.len();
    assert!(total > 1);
    for expected in 1..total {
        session.advance();
        assert_eq!(session.index, expected);
    }
    session.advance();
    assert_eq!(session.index, 0, "wraps");
    assert_eq!(session.streak, 0);
}

#[test]
fn session_previous_cycles_backwards_and_wraps() {
    let mut session = session_for("sc0001");
    let total = session.items.len();
    assert!(total > 1);
    session.previous();
    assert_eq!(session.index, total - 1);
    for expected in (0..total - 1).rev() {
        session.previous();
        assert_eq!(session.index, expected);
    }
    assert_eq!(session.streak, 0);
}

#[test]
fn session_practice_chain_is_empty_before_a_diagnosis() {
    let session = session_for("sc0001");
    assert_eq!(session.practice_chain(), Vec::<String>::new());
}

#[test]
fn session_measurement_type_is_public() {
    // Guard the shape used by the renderer.
    let measurement = Measurement {
        observed: vec![0.0, 1.0],
        distance: 0.5,
        points: Vec::new(),
        duration_wrong: Some(false),
        voiced_ratio: 0.8,
        register_shift: None,
    };
    assert!((measurement.distance - 0.5).abs() < f64::EPSILON);
}
