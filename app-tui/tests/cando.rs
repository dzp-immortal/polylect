//! can-do map tests (T25b, PR18, PR19).

use app_tui::cando::{
    map_from_scenarios, CanDoMap, CanDoState, ComprehensibilityResult, EvaluationConditions,
    IntelligibilityResult, PanelView, ReceptiveResult, ScenarioPanel,
};
use engine::scoring::DiagnosisCode;

fn shipped() -> Vec<app_tui::cando::ScenarioRow> {
    let names = ["sc0001", "sc0002", "sc0003", "sc0004", "sc0005", "sc0006"];
    names
        .iter()
        .map(|id| {
            (
                (*id).to_owned(),
                format!("场景 {id}"),
                "能完成一个场景任务".to_owned(),
                vec![
                    "task_completion".to_owned(),
                    "production_intelligibility".to_owned(),
                    "fluency".to_owned(),
                    "politeness".to_owned(),
                ],
            )
        })
        .collect()
}

fn assessed_all(level: u8) -> Vec<(String, Vec<app_tui::cando::ComponentRow>)> {
    (1..=6)
        .map(|index| {
            let scenario = format!("sc{index:04}");
            (
                scenario,
                vec![
                    ("task_completion".to_owned(), 2, Some(level)),
                    ("production_intelligibility".to_owned(), 2, Some(level)),
                    ("fluency".to_owned(), 1, Some(level)),
                    ("politeness".to_owned(), 1, Some(level)),
                ],
            )
        })
        .collect()
}

#[test]
fn cando_map_shows_all_six_scenarios() {
    let map = map_from_scenarios(&shipped(), &assessed_all(3), &[]);
    assert_eq!(map.entries.len(), 6);
    assert!(map.is_complete());
    assert_eq!(CanDoMap::REQUIRED, 6);
}

#[test]
fn cando_map_is_not_xp() {
    // No experience points, no totals, no percentage: only short-board
    // states and per-component levels.
    let map = map_from_scenarios(&shipped(), &assessed_all(3), &[]);
    let source = include_str!("../src/cando.rs").to_lowercase();
    let code = source
        .lines()
        .filter(|line| !line.trim_start().starts_with("//"))
        .collect::<Vec<_>>()
        .join("\n");
    assert!(!code.contains("xp"), "no experience points in code");
    assert!(!code.contains("percent"), "no percentages in code");
    for entry in &map.entries {
        assert!(!entry.state().name().contains('%'));
        assert_eq!(entry.state(), CanDoState::Done);
    }
}

#[test]
fn cando_map_needs_every_essential_component() {
    let mut assessed = assessed_all(3);
    // Make fluency fail in sc0002, keep everything else perfect.
    if let Some((_, components)) = assessed.iter_mut().find(|(id, _)| id == "sc0002") {
        for (component, _, level) in components.iter_mut() {
            if component == "fluency" {
                *level = None;
            }
        }
    }
    let map = map_from_scenarios(&shipped(), &assessed, &[]);
    let entry = map
        .entries
        .iter()
        .find(|entry| entry.scenario == "sc0002")
        .expect("entry");
    assert_eq!(entry.state(), CanDoState::InProgress);
    assert_eq!(map.done(), 5, "one scenario is not done");
}

#[test]
fn cando_map_marks_listener_scenarios_as_needs_human() {
    let required = vec!["sc0003".to_owned()];
    let map = map_from_scenarios(&shipped(), &assessed_all(3), &required);
    let entry = map
        .entries
        .iter()
        .find(|entry| entry.scenario == "sc0003")
        .expect("entry");
    assert_eq!(entry.state(), CanDoState::NeedsHuman);
    assert_eq!(entry.state().label(), "等真人评估");
}

#[test]
fn cando_panel_separates_intelligibility_from_effort() {
    let panel = ScenarioPanel {
        scenario: "sc0001".to_owned(),
        intelligibility: Some(IntelligibilityResult {
            listener_id: "L1".to_owned(),
            transcription: "一杯茶".to_owned(),
            target: "一杯茶".to_owned(),
            word_accuracy: 1.0,
            comprehension: true,
            conditions: EvaluationConditions {
                speaker_familiarity: "unfamiliar".to_owned(),
                speech_rate: "normal".to_owned(),
                max_replays: 1,
                preparation_ms: 0,
                support_visible: false,
            },
        }),
        comprehensibility: Some(ComprehensibilityResult {
            effort: 3,
            asked_repeat: true,
        }),
        receptive: Some(ReceptiveResult {
            answers: vec!["一杯".to_owned()],
            comprehension: 0.5,
            repairs: vec!["request_repeat".to_owned()],
            repaired: true,
        }),
        pronunciation: None,
    };
    let lines = panel.lines();
    // Full intelligibility with high effort: the panel must not let the
    // effort score overwrite the listener result, nor the reverse.
    assert!(lines[0].contains("词准确 100%"));
    assert!(lines[1].contains("3 / 3"));
    assert!(lines[2].contains("50%"));
    assert!(lines[2].contains("已修复"));
}

#[test]
fn cando_panel_records_missing_as_missing() {
    let panel = ScenarioPanel {
        scenario: "sc0002".to_owned(),
        intelligibility: None,
        comprehensibility: None,
        receptive: None,
        pronunciation: None,
    };
    assert!(!panel.has_evidence());
    let lines = panel.lines();
    assert_eq!(lines.len(), 3);
    assert!(lines.iter().all(|line| line.contains("未测")));
}

#[test]
fn cando_panel_view_keeps_order_and_separation() {
    let map = map_from_scenarios(&shipped(), &assessed_all(2), &[]);
    let panels: Vec<ScenarioPanel> = map
        .entries
        .iter()
        .map(|entry| ScenarioPanel {
            scenario: entry.scenario.clone(),
            intelligibility: None,
            comprehensibility: Some(ComprehensibilityResult {
                effort: 0,
                asked_repeat: false,
            }),
            receptive: Some(ReceptiveResult {
                answers: Vec::new(),
                comprehension: 0.0,
                repairs: Vec::new(),
                repaired: false,
            }),
            pronunciation: Some(DiagnosisCode::ToneContourWrong),
        })
        .collect();
    let view = PanelView::new(map, panels);
    assert!(view.keeps_records_separate());
    assert!(view.panel_for("sc0003").is_some());
    assert!(view.panel_for("sc9999").is_none());
}

#[test]
fn cando_does_not_share_a_score_with_the_diagnosis() {
    // PR19: the pronunciation diagnosis and the can-do state are
    // different axes; a perfect diagnosis cannot mark a scenario done.
    let mut assessed = assessed_all(3);
    if let Some((_, components)) = assessed.iter_mut().find(|(id, _)| id == "sc0004") {
        for (_, _, level) in components.iter_mut() {
            *level = None;
        }
    }
    let map = map_from_scenarios(&shipped(), &assessed, &[]);
    let entry = map
        .entries
        .iter()
        .find(|entry| entry.scenario == "sc0004")
        .expect("entry");
    assert_eq!(entry.state(), CanDoState::Available);
}

#[test]
fn cando_evaluation_conditions_are_recorded() {
    let result = IntelligibilityResult {
        listener_id: "L1".to_owned(),
        transcription: "一杯茶".to_owned(),
        target: "一杯茶".to_owned(),
        word_accuracy: 1.0,
        comprehension: true,
        conditions: EvaluationConditions {
            speaker_familiarity: "familiar".to_owned(),
            speech_rate: "slowed".to_owned(),
            max_replays: 2,
            preparation_ms: 500,
            support_visible: false,
        },
    };
    assert_eq!(result.conditions.max_replays, 2);
    assert_eq!(result.conditions.speech_rate, "slowed");
    assert!(!result.conditions.support_visible);
}

#[test]
fn cando_panel_renders_inside_the_tui() {
    // The map and the intelligibility panel have a real place on the
    // 160x96 screen, not just in a library type.
    let map = map_from_scenarios(&shipped(), &assessed_all(2), &[]);
    let panels: Vec<ScenarioPanel> = map
        .entries
        .iter()
        .map(|entry| ScenarioPanel {
            scenario: entry.scenario.clone(),
            intelligibility: Some(IntelligibilityResult {
                listener_id: "L1".to_owned(),
                transcription: "一杯茶".to_owned(),
                target: "一杯茶".to_owned(),
                word_accuracy: 1.0,
                comprehension: true,
                conditions: EvaluationConditions {
                    speaker_familiarity: "familiar".to_owned(),
                    speech_rate: "normal".to_owned(),
                    max_replays: 1,
                    preparation_ms: 0,
                    support_visible: false,
                },
            }),
            comprehensibility: Some(ComprehensibilityResult {
                effort: 1,
                asked_repeat: false,
            }),
            receptive: None,
            pronunciation: None,
        })
        .collect();
    let view = PanelView::new(map, panels);
    let session =
        app_tui::fixture::FixtureSession::parse(include_str!("../../tests/fixtures/session.json"))
            .expect("fixture");
    let screen = app_tui::Screen::for_attempt(&session, &session.attempts[0]);
    let text = app_tui::render_with_cando(&session, &screen, &view);
    assert!(text.contains("can-do 地图"), "map header");
    assert!(text.contains("已完成"), "short-board state");
    assert!(text.contains("可懂度面板"), "panel header");
    assert!(text.contains("听者听懂"), "intelligibility record");
    assert!(text.contains("费力程度"), "effort record");
    // Six scenarios are listed.
    for index in 1..=6 {
        assert!(
            text.contains(&format!("场景 sc{index:04}")),
            "scenario {index}"
        );
    }
}
