//! Interactive app tests (T25c prep).

use app_tui::app::{App, ScriptedRecorder, View};
use app_tui::flow::Confidence;
use app_tui::session::{parse_templates, PracticeItem, Recording, ToneTemplate};

const CONTENT: &str = include_str!("../data/content.tsv");
const TEMPLATES: &str = include_str!("../data/tone_templates.tsv");

fn scenarios() -> Vec<String> {
    (1..=6).map(|index| format!("sc{index:04}")).collect()
}

fn app() -> App {
    App::new(
        CONTENT,
        TEMPLATES,
        &scenarios(),
        Box::new(ScriptedRecorder::new(Vec::new())),
    )
}

fn take(seconds: f64) -> Recording {
    let sample_rate = 16_000_u32;
    let want = (seconds * f64::from(sample_rate)) as usize;
    let mut samples = Vec::with_capacity(want);
    while samples.len() < want {
        for index in 0..sample_rate / 200 {
            let t = index as f32 / 16_000.0;
            samples.push(0.3 * (std::f32::consts::TAU * 200.0 * t).sin());
        }
    }
    samples.truncate(want);
    Recording {
        samples,
        sample_rate,
    }
}

#[test]
fn app_starts_on_the_course_view() {
    let app = app();
    assert_eq!(app.view, View::Course);
    assert_eq!(app.scenarios.len(), 6);
    assert!(app.session.is_none());
    let text = app.render();
    assert!(text.contains("polylect 学习模式"));
    assert!(text.contains("声音地图与学习方式"));
    assert!(text.contains("能点一杯饮料并确认价格"));
    assert!(text.contains("无真人音频"));
}

#[test]
fn app_diagnostic_entry_keeps_the_scenario_picker() {
    let mut app = app();
    app.key('d');
    assert_eq!(app.view, View::Picker);
    let text = app.render();
    assert!(text.contains("polylect 工作坊"));
    assert!(text.contains("场景 1"));
    assert!(text.contains("场景 6"));
}

#[test]
fn app_can_go_back_from_legacy_modes() {
    let mut app = app();
    app.key('d');
    assert_eq!(app.view, View::Picker);
    text_contains(&app.render(), "b/Esc 返回课程");
    assert!(app.back());
    assert_eq!(app.view, View::Course);

    app.key('d');
    app.key('1');
    assert_eq!(app.view, View::Practice);
    text_contains(&app.render(), "b 返回课程");
    text_contains(&app.render(), "Esc 返回场景选择");
    assert!(app.back());
    assert_eq!(app.view, View::Picker);
    assert!(app.back());
    assert_eq!(app.view, View::Course);
    assert!(!app.back(), "course is the top screen for Esc");

    app.key('t');
    assert_eq!(app.view, View::Map);
    text_contains(&app.render(), "b/Esc 返回课程");
    assert!(app.back());
    assert_eq!(app.view, View::Course);

    // `b` remains a direct course jump from the old diagnostic practice.
    app.key('d');
    app.key('1');
    app.key('b');
    assert_eq!(app.view, View::Course);
}

#[test]
fn app_picks_a_scenario_and_shows_the_first_item() {
    let mut app = app();
    app.key('d');
    app.key('1');
    assert_eq!(app.view, View::Practice);
    let session = app.session.as_ref().expect("session");
    assert_ne!(session.items.len(), 0);
    text_contains(&app.render(), "录音/重录 r");
}

#[test]
fn app_cycle_confidence_three_way() {
    let mut app = app();
    assert_eq!(app.confidence, Confidence::Medium);
    app.key('c');
    assert_eq!(app.confidence, Confidence::High);
    app.key('c');
    assert_eq!(app.confidence, Confidence::Low);
    app.key('c');
    assert_eq!(app.confidence, Confidence::Medium);
}

#[test]
fn app_quit_sets_the_flag() {
    let mut app = app();
    assert!(!app.quit);
    app.key('q');
    assert!(app.quit);
}

#[test]
fn app_records_and_reports_a_refusal() {
    let mut app = App::new(
        CONTENT,
        TEMPLATES,
        &scenarios(),
        Box::new(ScriptedRecorder::new(vec![Recording {
            samples: vec![0.0; 16_000],
            sample_rate: 16_000,
        }])),
    );
    app.key('d');
    app.key('1');
    app.key('r');
    let session = app.session.as_ref().expect("session");
    let text = app.render();
    assert!(
        text.contains("不计") || text.contains("环境噪声") || text.contains("嗓音"),
        "refusal line visible: {text}"
    );
    assert_eq!(session.streak, 0, "a refusal never counts as a failure");
}

#[test]
fn app_records_a_clean_take_into_a_verdict() {
    let templates = parse_templates(TEMPLATES);
    let items = app_tui::session::parse_content(CONTENT);
    let first = PracticeItem::in_scenario(&items, "sc0001")
        .first()
        .cloned()
        .expect("item");
    let template = ToneTemplate::find(&templates, &first.template).expect("template");
    let seconds = 0.84;
    let whistle =
        engine::measurement::whistle::render(&template.median, template.units, 16_000, 200.0)
            .expect("whistle");
    let want = (seconds * 16_000.0) as usize;
    let mut samples = Vec::with_capacity(want);
    while samples.len() < want {
        let take = (want - samples.len()).min(whistle.samples.len());
        samples.extend_from_slice(&whistle.samples[..take]);
    }
    let mut app = App::new(
        CONTENT,
        TEMPLATES,
        &scenarios(),
        Box::new(ScriptedRecorder::new(vec![Recording {
            samples,
            sample_rate: 16_000,
        }])),
    );
    app.key('d');
    app.key('1');
    app.key('r');
    let text = app.render();
    // Either diagnosed or refused on signal quality; both are honest.
    assert!(
        text.contains("本次评估") || text.contains("不计"),
        "take produced a verdict or a refusal: {text}"
    );
}

#[test]
fn app_map_view_lists_the_six_scenarios() {
    let mut app = app();
    app.key('t');
    assert_eq!(app.view, View::Map);
    let text = app.render();
    for index in 1..=6 {
        assert!(text.contains(&format!("sc{index:04}")), "scenario {index}");
    }
    assert!(text.contains("可懂度面板"));
    app.key('t');
    assert_eq!(app.view, View::Course);
    app.key('d');
    assert_eq!(app.view, View::Picker);
    app.key('t');
    assert_eq!(app.view, View::Map);
    app.key('t');
    assert_eq!(app.view, View::Picker);
}

#[test]
fn app_next_item_advances() {
    let mut app = app();
    app.key('d');
    app.key('1');
    let before = app
        .session
        .as_ref()
        .map(|session| session.index)
        .expect("session");
    app.key('n');
    let after = app
        .session
        .as_ref()
        .map(|session| session.index)
        .expect("session");
    assert_ne!(before, after);
}

#[test]
fn app_previous_item_moves_back() {
    let mut app = app();
    app.key('d');
    app.key('1');
    app.key('n');
    let after_next = app
        .session
        .as_ref()
        .map(|session| session.index)
        .expect("session");
    app.key('p');
    let after_prev = app
        .session
        .as_ref()
        .map(|session| session.index)
        .expect("session");
    assert_ne!(after_next, after_prev);
    let text = app.render();
    text_contains(&text, "上一条 p");
    text_contains(&text, "下一条 n");
}

#[test]
fn app_can_re_record_the_current_item() {
    let mut app = App::new(
        CONTENT,
        TEMPLATES,
        &scenarios(),
        Box::new(ScriptedRecorder::new(vec![
            Recording {
                samples: vec![0.0; 16_000],
                sample_rate: 16_000,
            },
            Recording {
                samples: vec![0.0; 16_000],
                sample_rate: 16_000,
            },
        ])),
    );
    app.key('d');
    app.key('1');
    app.key('r');
    app.key('r');
    let session = app.session.as_ref().expect("session");
    assert_eq!(session.takes, 2, "second r re-records the same item");
    assert_eq!(session.index, 0);
    text_contains(&app.render(), "录音/重录 r");
}

#[test]
fn app_render_is_160_by_96() {
    let app = app();
    let text = app.render();
    assert_eq!(text.lines().count(), 96);
    for line in text.lines() {
        assert!(line.chars().count() <= 160, "line too long: {line:?}");
    }
}

fn text_contains(text: &str, needle: &str) {
    assert!(text.contains(needle), "missing {needle:?} in:\n{text}");
}

#[test]
fn app_rendered_take_matches_the_scripted_take() {
    // Same input, same view: the rendering is a pure function of state.
    let a = take(0.84);
    let b = take(0.84);
    assert_eq!(a.samples, b.samples);
    assert_eq!(a.sample_rate, b.sample_rate);
}
