//! Learning-mode TUI tests (T34 / PR26).

use app_tui::app::{App, ScriptedRecorder, View};
use app_tui::lesson::{Completion, Curriculum};
use app_tui::session::ToneTemplate;
use app_tui::session::{parse_content, parse_templates, PracticeItem, Recording};

const CONTENT: &str = include_str!("../data/content.tsv");
const TEMPLATES: &str = include_str!("../data/tone_templates.tsv");
const LESSONS: &str = include_str!("../data/lessons.tsv");
const ACTIVITIES: &str = include_str!("../data/activities.tsv");

fn scenarios() -> Vec<String> {
    (1..=6).map(|index| format!("sc{index:04}")).collect()
}

fn app_with(takes: Vec<Recording>) -> App {
    App::with_curriculum(
        CONTENT,
        TEMPLATES,
        LESSONS,
        ACTIVITIES,
        &scenarios(),
        Box::new(ScriptedRecorder::new(takes)),
    )
}

fn silence() -> Recording {
    Recording {
        samples: vec![0.0; 16_000],
        sample_rate: 16_000,
    }
}

fn whistle_for(item_id: &str) -> Recording {
    let templates = parse_templates(TEMPLATES);
    let items = parse_content(CONTENT);
    let item = items
        .iter()
        .find(|item| item.id == item_id)
        .cloned()
        .expect("practice target in TUI content");
    let template = ToneTemplate::find(&templates, &item.template).expect("template");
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
    Recording {
        samples,
        sample_rate: 16_000,
    }
}

#[test]
fn lesson_catalog_parses_the_shipped_tsv() {
    let curriculum = Curriculum::parse(LESSONS, ACTIVITIES);
    assert_eq!(curriculum.lessons.len(), 31);
    assert_eq!(curriculum.activities.len(), 52);
    assert_eq!(curriculum.units().len(), 7);
    assert_eq!(
        curriculum.activities_for("les-sc0001-01").len(),
        2,
        "sc0001 lesson 1 has two activities"
    );
    for activity in &curriculum.activities {
        assert!(!activity.title.trim().is_empty(), "{}", activity.id);
        assert!(!activity.objective.trim().is_empty(), "{}", activity.id);
        assert!(!activity.content.trim().is_empty(), "{}", activity.id);
        if activity.audio_status != "available" {
            assert!(!activity.fallback.trim().is_empty(), "{}", activity.id);
            assert!(activity.content.contains("文本回退"), "{}", activity.id);
        }
        if activity.recording != "none" {
            assert!(
                matches!(
                    activity.kind.as_str(),
                    "guided_output" | "scenario_task" | "transfer"
                ),
                "{}",
                activity.id
            );
        }
    }
}

#[test]
fn test_lesson_flow_tui() {
    let mut app = app_with(Vec::new());
    assert_eq!(app.view, View::Course);
    let course = app.render();
    assert!(course.contains("学习模式"), "{course}");
    assert!(course.contains("点饮料"), "{course}");
    assert!(course.contains("声音地图与学习方式"), "{course}");
    assert!(
        course.contains("知道先理解、再辨听、再产出的学习顺序"),
        "{course}"
    );
    assert!(course.contains("能点一杯饮料并确认价格"), "{course}");
    assert!(course.contains("无真人音频"), "{course}");
    assert!(course.contains("进度"), "{course}");

    app.key('j');
    assert_eq!(app.learning.selected_lesson, 1);
    app.key('k');
    assert_eq!(app.learning.selected_lesson, 0);
    app.key('l');
    assert_eq!(app.view, View::Lesson);
    let lesson = app.render();
    assert!(lesson.contains("声音地图与学习方式"), "{lesson}");
    assert!(lesson.contains("活动 1/4"), "{lesson}");
    assert!(lesson.contains("目标："), "{lesson}");
    assert!(lesson.contains("synthetic_only"), "{lesson}");
    assert!(lesson.contains("无真人音频"), "{lesson}");
    assert!(lesson.contains("回退："), "{lesson}");

    app.key('s');
    let progress = app
        .learning
        .progress_for("act-orientation-01-01")
        .expect("progress");
    assert_eq!(
        progress.completion,
        Completion::TextCompletedListeningPending
    );
    assert!(progress.listening_pending);
    assert!(progress.test_attempt.is_none());
    assert_eq!(progress.practice_attempts, 0);
    let text = app.render();
    assert!(text.contains("听力待补"), "{text}");
    assert!(!text.contains("已掌握听力"), "{text}");

    app.key('n');
    assert_eq!(app.learning.current_activity, 1);
    let text = app.render();
    assert!(text.contains("活动 2/4"), "{text}");

    app.key('b');
    assert_eq!(app.view, View::Course);
    assert!(app.render().contains("1/52"));

    app.key('d');
    assert_eq!(app.view, View::Picker);
    app.key('1');
    assert_eq!(app.view, View::Practice);
    assert!(app.render().contains("录音/重录 r"));
}

#[test]
fn lesson_practice_recording_reuses_diagnosis_feedback() {
    let mut app = app_with(vec![whistle_for("w0102")]);
    assert!(app.open_lesson_by_id("les-sc0001-03"));
    assert_eq!(app.view, View::Lesson);
    let text = app.render();
    assert!(text.contains("练习态录音"), "{text}");
    assert!(text.contains("复用现有诊断与反馈"), "{text}");
    assert!(text.contains("录音目标："), "{text}");
    assert!(text.contains("内容："), "{text}");
    assert!(text.contains("· "), "{text}");
    assert!(text.contains("不是整句评分"), "{text}");
    app.key('r');
    let progress = app
        .learning
        .progress_for("act-sc0001-03-01")
        .expect("progress");
    assert_eq!(progress.practice_attempts, 1);
    assert!(progress.test_attempt.is_none());
    assert_ne!(app.learning.last_feedback.len(), 0);
    let text = app.render();
    assert!(
        text.contains("本次评估") || text.contains("下一步：") || text.contains("不计"),
        "practice feedback visible: {text}"
    );
    assert!(text.contains("练习尝试：1"), "{text}");
    assert_eq!(
        app.learning
            .progress_for("act-sc0001-04-01")
            .unwrap()
            .practice_attempts,
        0
    );
}

#[test]
fn lesson_test_mode_records_first_test_without_immediate_feedback() {
    let mut app = app_with(vec![silence(), silence()]);
    assert!(app.open_lesson_by_id("les-sc0001-04"));
    let text = app.render();
    assert!(text.contains("测试态"), "{text}");
    assert!(text.contains("不即时给过程反馈或重试"), "{text}");
    app.key('r');
    let progress = app
        .learning
        .progress_for("act-sc0001-04-01")
        .expect("progress");
    let attempt = progress.test_attempt.as_ref().expect("first Test Attempt");
    assert!(!attempt.evaluable);
    assert!(!attempt.countable, "NotEvaluable never counts as failure");
    assert_eq!(progress.not_evaluable, 1);
    assert_eq!(app.learning.last_feedback.len(), 0);
    let text = app.render();
    assert!(text.contains("首次 Test"), "{text}");
    assert!(text.contains("不计失败"), "{text}");
    assert!(
        !text.contains("下一步："),
        "no immediate process feedback: {text}"
    );
    let saved = attempt.clone();

    app.key('r');
    let progress = app
        .learning
        .progress_for("act-sc0001-04-01")
        .expect("progress");
    assert_eq!(progress.test_attempt.as_ref(), Some(&saved));
    assert_eq!(progress.practice_attempts, 1);
    assert_eq!(progress.practice_retries, 1);
    let text = app.render();
    assert!(text.contains("重试另记练习"), "{text}");
    assert!(text.contains("练习尝试：1"), "{text}");
}

#[test]
fn lesson_recording_refusal_is_not_evaluable_and_not_a_failure() {
    let mut app = app_with(vec![silence()]);
    assert!(app.open_lesson_by_id("les-sc0001-03"));
    app.key('r');
    let progress = app
        .learning
        .progress_for("act-sc0001-03-01")
        .expect("progress");
    assert_eq!(progress.practice_attempts, 1);
    assert_eq!(progress.not_evaluable, 1);
    assert!(progress.test_attempt.is_none());
    let text = app.render();
    assert!(
        text.contains("不计掌握度") || text.contains("不算失败"),
        "{text}"
    );
}

#[test]
fn lesson_progress_is_in_memory_only_between_apps() {
    let mut first = app_with(Vec::new());
    assert!(first.open_lesson_by_id("les-sc0001-01"));
    first.key('s');
    assert_eq!(
        first.learning.overall_completion(),
        (1, 52),
        "one activity completed in this process"
    );
    let second = app_with(Vec::new());
    assert_eq!(
        second.learning.overall_completion(),
        (0, 52),
        "a fresh app has no persisted progress"
    );
}

#[test]
fn lesson_tui_keeps_old_single_character_diagnostic() {
    let mut app = app_with(Vec::new());
    app.key('d');
    assert_eq!(app.view, View::Picker);
    app.key('1');
    assert_eq!(app.view, View::Practice);
    assert_ne!(app.items.len(), 0);
    let item = PracticeItem::in_scenario(&app.items, "sc0001")
        .first()
        .cloned()
        .expect("scenario item");
    assert_ne!(item.hanzi, "");
}
