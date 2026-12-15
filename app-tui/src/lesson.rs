//! Learning-mode curriculum state for the TUI (T34 / PR26).
//!
//! The app parses only the generated TSV files: `lessons.tsv` and
//! `activities.tsv`. All unit, lesson, activity and fallback text comes
//! from those files; nothing in this module hard-codes course content.
//!
//! Progress lives in memory only. Practice recordings reuse the existing
//! [`Session`] gate/diagnosis/feedback path, while test-mode recordings
//! first record a Test Attempt without immediate feedback or retry; a
//! later retry is counted as practice. Missing audio is shown as a text
//! fallback with the listening target left pending.

use std::collections::BTreeMap;

use engine::scoring::diagnose::DiagnosisCode;

use crate::flow::Confidence;
use crate::session::{
    retest_line, PracticeItem, Recorder, Session, SessionPhase, Thresholds, ToneTemplate,
};

/// Unescape the TSV field escapes emitted by `tui_content.py`.
fn unescape_field(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    let mut chars = value.chars();
    while let Some(character) = chars.next() {
        if character != '\\' {
            out.push(character);
            continue;
        }
        match chars.next() {
            Some('n') => out.push('\n'),
            Some('t') => out.push('\t'),
            Some('r') => out.push('\r'),
            Some('\\') | None => out.push('\\'),
            Some(other) => {
                out.push('\\');
                out.push(other);
            }
        }
    }
    out
}

fn optional(value: &str) -> Option<String> {
    if value.is_empty() {
        None
    } else {
        Some(unescape_field(value))
    }
}

/// One lesson row from `lessons.tsv`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Lesson {
    /// Unit id.
    pub unit_id: String,
    /// Unit title.
    pub unit_title: String,
    /// Scenario id, empty for Orientation.
    pub scenario_id: Option<String>,
    /// Unit can-do statement.
    pub can_do: String,
    /// Lesson id.
    pub id: String,
    /// Order inside the unit.
    pub order: usize,
    /// Lesson title.
    pub title: String,
    /// Lesson objective.
    pub objective: String,
    /// Aggregated audio status for the lesson.
    pub audio_summary: String,
}

impl Lesson {
    /// Parse one lesson TSV line, skipping the header.
    #[must_use]
    pub fn parse_line(line: &str) -> Option<Self> {
        if line.starts_with("unit_id\t") || line.trim().is_empty() {
            return None;
        }
        let columns: Vec<&str> = line.split('\t').collect();
        if columns.len() != 9 {
            return None;
        }
        Some(Self {
            unit_id: unescape_field(columns[0]),
            unit_title: unescape_field(columns[1]),
            scenario_id: optional(columns[2]),
            can_do: unescape_field(columns[3]),
            id: unescape_field(columns[4]),
            order: columns[5].parse().ok()?,
            title: unescape_field(columns[6]),
            objective: unescape_field(columns[7]),
            audio_summary: unescape_field(columns[8]),
        })
    }
}

/// One activity row from `activities.tsv`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Activity {
    /// Activity id.
    pub id: String,
    /// Lesson id.
    pub lesson_id: String,
    /// Order inside the lesson.
    pub order: usize,
    /// Activity kind.
    pub kind: String,
    /// Four-strands strand.
    pub strand: String,
    /// Activity objective.
    pub objective: String,
    /// Activity title.
    pub title: String,
    /// Learner instruction.
    pub instruction: String,
    /// Derived display text.
    pub content: String,
    /// Source references (`kind:id`).
    pub materials: Vec<String>,
    /// Success criterion.
    pub success_criterion: String,
    /// Feedback script id, if any.
    pub feedback_script_id: Option<String>,
    /// practice | formative | summative | placement.
    pub assessment_role: String,
    /// none | optional | required.
    pub recording: String,
    /// none | optional | required.
    pub audio_requirement: String,
    /// `missing` | `synthetic_only` | `partial` | `available`.
    pub audio_status: String,
    /// Honest text fallback.
    pub fallback: String,
    /// `PracticeItemId`, if any.
    pub practice_item_id: Option<String>,
    /// Resolved practice target, if any.
    pub practice_target_id: Option<String>,
    /// Scenario id, if any.
    pub scenario_id: Option<String>,
}

impl Activity {
    /// Parse one activity TSV line, skipping the header.
    #[must_use]
    pub fn parse_line(line: &str) -> Option<Self> {
        if line.starts_with("activity_id\t") || line.trim().is_empty() {
            return None;
        }
        let columns: Vec<&str> = line.split('\t').collect();
        if columns.len() != 20 {
            return None;
        }
        let materials = columns[9]
            .split(',')
            .filter(|reference| !reference.is_empty())
            .map(unescape_field)
            .collect();
        Some(Self {
            id: unescape_field(columns[0]),
            lesson_id: unescape_field(columns[1]),
            order: columns[2].parse().ok()?,
            kind: unescape_field(columns[3]),
            strand: unescape_field(columns[4]),
            objective: unescape_field(columns[5]),
            title: unescape_field(columns[6]),
            instruction: unescape_field(columns[7]),
            content: unescape_field(columns[8]),
            materials,
            success_criterion: unescape_field(columns[10]),
            feedback_script_id: optional(columns[11]),
            assessment_role: unescape_field(columns[12]),
            recording: unescape_field(columns[13]),
            audio_requirement: unescape_field(columns[14]),
            audio_status: unescape_field(columns[15]),
            fallback: unescape_field(columns[16]),
            practice_item_id: optional(columns[17]),
            practice_target_id: optional(columns[18]),
            scenario_id: optional(columns[19]),
        })
    }

    /// Whether the activity is in test mode (summative/placement).
    #[must_use]
    pub fn is_test_mode(&self) -> bool {
        matches!(self.assessment_role.as_str(), "summative" | "placement")
    }

    /// Whether the activity offers recording with a resolved target.
    #[must_use]
    pub fn can_record(&self) -> bool {
        self.recording != "none"
            && self
                .practice_target_id
                .as_deref()
                .is_some_and(|target| !target.is_empty())
    }

    /// Whether an audio goal is waiting for real human audio.
    #[must_use]
    pub fn listening_pending(&self) -> bool {
        self.audio_requirement != "none" && self.audio_status != "available"
    }

    /// Whether this activity lacks real human audio.
    #[must_use]
    pub fn lacks_real_audio(&self) -> bool {
        self.audio_status != "available"
    }
}

/// One display unit derived from the lesson rows.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Unit {
    /// Unit id.
    pub id: String,
    /// Unit title.
    pub title: String,
    /// Scenario id, if any.
    pub scenario_id: Option<String>,
    /// Unit can-do statement.
    pub can_do: String,
    /// Lessons in this unit, in order.
    pub lesson_ids: Vec<String>,
}

/// Parsed curriculum TSV data.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Curriculum {
    /// Lessons in display order.
    pub lessons: Vec<Lesson>,
    /// Activities in display order.
    pub activities: Vec<Activity>,
}

impl Curriculum {
    /// Parse the two shared TSV files.
    #[must_use]
    pub fn parse(lessons_tsv: &str, activities_tsv: &str) -> Self {
        Self {
            lessons: lessons_tsv.lines().filter_map(Lesson::parse_line).collect(),
            activities: activities_tsv
                .lines()
                .filter_map(Activity::parse_line)
                .collect(),
        }
    }

    /// Build units by first appearance of each unit id.
    #[must_use]
    pub fn units(&self) -> Vec<Unit> {
        let mut units: Vec<Unit> = Vec::new();
        for lesson in &self.lessons {
            if let Some(unit) = units.iter_mut().find(|unit| unit.id == lesson.unit_id) {
                unit.lesson_ids.push(lesson.id.clone());
            } else {
                units.push(Unit {
                    id: lesson.unit_id.clone(),
                    title: lesson.unit_title.clone(),
                    scenario_id: lesson.scenario_id.clone(),
                    can_do: lesson.can_do.clone(),
                    lesson_ids: vec![lesson.id.clone()],
                });
            }
        }
        units
    }

    /// Activities for one lesson, sorted by their order.
    #[must_use]
    pub fn activities_for(&self, lesson_id: &str) -> Vec<&Activity> {
        let mut activities: Vec<&Activity> = self
            .activities
            .iter()
            .filter(|activity| activity.lesson_id == lesson_id)
            .collect();
        activities.sort_by_key(|activity| activity.order);
        activities
    }
}

/// In-memory completion state for one activity.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Completion {
    /// Not started.
    #[default]
    NotStarted,
    /// A practice recording or visit is in progress.
    InProgress,
    /// Done without a pending listening goal.
    Completed,
    /// Text fallback completed; listening target stays pending.
    TextCompletedListeningPending,
}

impl Completion {
    /// Whether the activity counts as completed in the curriculum.
    #[must_use]
    pub fn is_completed(self) -> bool {
        matches!(self, Self::Completed | Self::TextCompletedListeningPending)
    }

    /// Learner-facing status label.
    #[must_use]
    pub fn label(self) -> &'static str {
        match self {
            Self::NotStarted => "未开始",
            Self::InProgress => "进行中",
            Self::Completed => "已完成",
            Self::TextCompletedListeningPending => "文本回退完成 / 听力待补",
        }
    }
}

/// One recorded first Test Attempt.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TestAttempt {
    /// Whether the take could be evaluated.
    pub evaluable: bool,
    /// Whether it counts as a countable result (never for `NotEvaluable`).
    pub countable: bool,
    /// Primary diagnosis code, if evaluated.
    pub code: Option<String>,
    /// Learner-facing record line.
    pub line: String,
}

/// Per-activity in-memory progress.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct ActivityProgress {
    /// Completion state.
    pub completion: Completion,
    /// Whether the listening target is still pending.
    pub listening_pending: bool,
    /// First Test Attempt, if recorded.
    pub test_attempt: Option<TestAttempt>,
    /// Number of practice attempts (including retries after a test).
    pub practice_attempts: u32,
    /// Number of practice retries after a recorded Test Attempt.
    pub practice_retries: u32,
    /// Number of `NotEvaluable` takes (never failure counts).
    pub not_evaluable: u32,
}

/// TUI learning-mode state, kept in memory only.
#[derive(Debug, Clone)]
pub struct LearningState {
    /// Parsed curriculum.
    pub curriculum: Curriculum,
    /// Selected lesson in the course view.
    pub selected_lesson: usize,
    /// Opened lesson, if any.
    pub current_lesson: Option<usize>,
    /// Current activity index inside the opened lesson.
    pub current_activity: usize,
    /// Progress keyed by activity id.
    pub progress: BTreeMap<String, ActivityProgress>,
    /// Practice session reused for the current recording activity.
    pub session: Option<Session>,
    session_activity: Option<String>,
    /// Feedback lines from the last practice attempt.
    pub last_feedback: Vec<String>,
    /// Status / refusal / test-record notice.
    pub last_message: Option<String>,
}

impl LearningState {
    /// Build state from the shared TSV files.
    #[must_use]
    pub fn new(lessons_tsv: &str, activities_tsv: &str) -> Self {
        let curriculum = Curriculum::parse(lessons_tsv, activities_tsv);
        let progress = curriculum
            .activities
            .iter()
            .map(|activity| (activity.id.clone(), ActivityProgress::default()))
            .collect();
        Self {
            curriculum,
            selected_lesson: 0,
            current_lesson: None,
            current_activity: 0,
            progress,
            session: None,
            session_activity: None,
            last_feedback: Vec::new(),
            last_message: None,
        }
    }

    /// Move the course selection to the next lesson.
    pub fn next_lesson(&mut self) {
        if self.curriculum.lessons.is_empty() {
            return;
        }
        self.selected_lesson = (self.selected_lesson + 1).min(self.curriculum.lessons.len() - 1);
    }

    /// Move the course selection to the previous lesson.
    pub fn prev_lesson(&mut self) {
        self.selected_lesson = self.selected_lesson.saturating_sub(1);
    }

    /// The lesson selected in the course view.
    #[must_use]
    pub fn selected_lesson(&self) -> Option<&Lesson> {
        self.curriculum.lessons.get(self.selected_lesson)
    }

    /// Open the selected lesson.
    pub fn open_selected_lesson(&mut self) -> bool {
        self.open_lesson(self.selected_lesson)
    }

    /// Open a lesson by index.
    pub fn open_lesson(&mut self, index: usize) -> bool {
        if index >= self.curriculum.lessons.len() {
            return false;
        }
        self.selected_lesson = index;
        self.current_lesson = Some(index);
        self.current_activity = 0;
        self.reset_transient();
        true
    }

    /// Open a lesson by id.
    pub fn open_lesson_by_id(&mut self, lesson_id: &str) -> bool {
        let Some(index) = self
            .curriculum
            .lessons
            .iter()
            .position(|lesson| lesson.id == lesson_id)
        else {
            return false;
        };
        self.open_lesson(index)
    }

    /// The opened lesson.
    #[must_use]
    pub fn current_lesson(&self) -> Option<&Lesson> {
        self.curriculum.lessons.get(self.current_lesson?)
    }

    /// Activities in the opened lesson.
    #[must_use]
    pub fn current_activities(&self) -> Vec<&Activity> {
        self.current_lesson()
            .map(|lesson| self.curriculum.activities_for(&lesson.id))
            .unwrap_or_default()
    }

    /// The current activity.
    #[must_use]
    pub fn current_activity(&self) -> Option<&Activity> {
        self.current_activities()
            .get(self.current_activity)
            .copied()
    }

    /// Progress for one activity.
    #[must_use]
    pub fn progress_for(&self, activity_id: &str) -> Option<&ActivityProgress> {
        self.progress.get(activity_id)
    }

    /// Completed/total activities for a lesson.
    #[must_use]
    pub fn lesson_completion(&self, lesson: &Lesson) -> (usize, usize) {
        let activities = self.curriculum.activities_for(&lesson.id);
        let completed = activities
            .iter()
            .filter(|activity| {
                self.progress
                    .get(&activity.id)
                    .is_some_and(|progress| progress.completion.is_completed())
            })
            .count();
        (completed, activities.len())
    }

    /// Completed/total activities for the whole curriculum.
    #[must_use]
    pub fn overall_completion(&self) -> (usize, usize) {
        let total = self.curriculum.activities.len();
        let completed = self
            .curriculum
            .activities
            .iter()
            .filter(|activity| {
                self.progress
                    .get(&activity.id)
                    .is_some_and(|progress| progress.completion.is_completed())
            })
            .count();
        (completed, total)
    }

    /// Move to the next activity in the opened lesson.
    pub fn next_activity(&mut self) {
        let len = self.current_activities().len();
        if len == 0 {
            return;
        }
        self.current_activity = (self.current_activity + 1).min(len - 1);
        self.reset_transient();
    }

    /// Move to the previous activity in the opened lesson.
    pub fn prev_activity(&mut self) {
        self.current_activity = self.current_activity.saturating_sub(1);
        self.reset_transient();
    }

    fn reset_transient(&mut self) {
        self.session = None;
        self.session_activity = None;
        self.last_feedback.clear();
        self.last_message = None;
    }

    /// Mark the current activity done by self-check (no mastery Attempt).
    pub fn complete_current(&mut self) -> bool {
        let Some(activity) = self.current_activity().cloned() else {
            return false;
        };
        let pending = activity.listening_pending();
        let progress = self.progress.entry(activity.id.clone()).or_default();
        progress.listening_pending |= pending;
        progress.completion = if pending {
            Completion::TextCompletedListeningPending
        } else {
            Completion::Completed
        };
        self.last_feedback.clear();
        self.last_message = Some(if pending {
            "文本回退完成 / 听力待补（不记作听力掌握，自检不生成掌握度 Attempt）".to_owned()
        } else {
            "活动已完成（自检，不生成掌握度 Attempt）".to_owned()
        });
        true
    }

    /// Record one take for the current activity.
    ///
    /// Returns `true` when a take was recorded (evaluated or `NotEvaluable`).
    #[allow(clippy::too_many_lines)]
    pub fn record_current(
        &mut self,
        content_items: &[PracticeItem],
        templates: &[ToneTemplate],
        recorder: &mut dyn Recorder,
        confidence: Confidence,
    ) -> bool {
        let Some(activity) = self.current_activity().cloned() else {
            return false;
        };
        if !activity.can_record() {
            self.last_message = Some("这个活动不需要录音；按 s 完成自检。".to_owned());
            return false;
        }
        let Some(target_id) = activity.practice_target_id.as_deref() else {
            self.last_message = Some("这个活动没有可用的练习目标。".to_owned());
            return false;
        };
        let Some(item) = content_items
            .iter()
            .find(|item| item.id == target_id)
            .cloned()
        else {
            self.last_message = Some(format!("找不到练习目标：{target_id}"));
            return false;
        };
        let already_tested = self
            .progress
            .get(&activity.id)
            .and_then(|progress| progress.test_attempt.as_ref())
            .is_some();
        let first_test = activity.is_test_mode() && !already_tested;
        if first_test {
            return self.record_first_test(&activity, &item, templates, recorder, confidence);
        }
        let retry_after_test = activity.is_test_mode() && already_tested;
        if self.session.is_none() || self.session_activity.as_deref() != Some(activity.id.as_str())
        {
            self.session = Some(Session::start(
                vec![item],
                templates.to_vec(),
                Thresholds::default(),
            ));
            self.session_activity = Some(activity.id.clone());
        }
        let max_seconds = self
            .session
            .as_ref()
            .map_or(1.0, |session| (session.expected_seconds() * 2.0).max(1.0));
        let recording = match recorder.record(max_seconds) {
            Ok(recording) => recording,
            Err(error) => {
                self.last_message = Some(format!("录音失败：{}", error.reason));
                return false;
            }
        };
        let submit = if let Some(session) = self.session.as_mut() {
            session.submit(&recording, confidence)
        } else {
            self.last_message = Some("练习会话不可用。".to_owned());
            return false;
        };
        if let Err(error) = submit {
            self.last_message = Some(format!("测量失败：{error:?}"));
            return false;
        }
        let (feedback, not_evaluable) = match self.session.as_ref().map(|session| &session.phase) {
            Some(SessionPhase::Refused { line, .. }) => (
                vec![line.clone(), "这次不计掌握度；不算失败。".to_owned()],
                true,
            ),
            Some(SessionPhase::Diagnosed { outcome, .. }) => {
                let mut lines = vec![outcome.verdict.scope_line()];
                for message in &outcome.feedback.messages {
                    lines.push(format!(
                        "· {}：{} → {}",
                        message.kind.name(),
                        message.evidence,
                        message.next_action
                    ));
                }
                lines.push(format!(
                    "下一步：{}（{}）",
                    outcome.next_action,
                    retest_line(outcome.verdict.primary)
                ));
                let refused = outcome.verdict.primary == DiagnosisCode::NotEvaluable
                    || !outcome.verdict.countable;
                (lines, refused)
            }
            _ => (vec!["已录音，等待诊断。".to_owned()], false),
        };
        let progress = self.progress.entry(activity.id.clone()).or_default();
        progress.practice_attempts = progress.practice_attempts.saturating_add(1);
        if not_evaluable {
            progress.not_evaluable = progress.not_evaluable.saturating_add(1);
        }
        if retry_after_test {
            progress.practice_retries = progress.practice_retries.saturating_add(1);
        }
        if !progress.completion.is_completed() {
            progress.completion = Completion::InProgress;
        }
        self.last_feedback = feedback;
        self.last_message = if retry_after_test {
            Some("测试后的重试已另记练习。".to_owned())
        } else {
            None
        };
        true
    }

    fn record_first_test(
        &mut self,
        activity: &Activity,
        item: &PracticeItem,
        templates: &[ToneTemplate],
        recorder: &mut dyn Recorder,
        confidence: Confidence,
    ) -> bool {
        let mut session = Session::start(
            vec![item.clone()],
            templates.to_vec(),
            Thresholds::default(),
        );
        let max_seconds = (session.expected_seconds() * 2.0).max(1.0);
        let recording = match recorder.record(max_seconds) {
            Ok(recording) => recording,
            Err(error) => {
                self.last_message = Some(format!("录音失败：{}", error.reason));
                return false;
            }
        };
        if let Err(error) = session.submit(&recording, confidence) {
            self.last_message = Some(format!("测量失败：{error:?}"));
            return false;
        }
        let (attempt, not_evaluable) = match &session.phase {
            SessionPhase::Refused { line, .. } => (
                TestAttempt {
                    evaluable: false,
                    countable: false,
                    code: None,
                    line: format!("{line}；这次不可评（NotEvaluable），不计失败。"),
                },
                true,
            ),
            SessionPhase::Diagnosed { outcome, .. } => {
                let primary = outcome.verdict.primary;
                let evaluable = outcome.verdict.countable && primary != DiagnosisCode::NotEvaluable;
                let line = if evaluable {
                    "首次测试尝试已记录（不即时反馈或重试）".to_owned()
                } else {
                    "这次不可评（NotEvaluable），不计失败；已记录首次测试尝试。".to_owned()
                };
                (
                    TestAttempt {
                        evaluable,
                        countable: evaluable,
                        code: evaluable.then(|| primary.to_string()),
                        line,
                    },
                    !evaluable,
                )
            }
            _ => (
                TestAttempt {
                    evaluable: false,
                    countable: false,
                    code: None,
                    line: "已记录首次测试尝试。".to_owned(),
                },
                true,
            ),
        };
        let progress = self.progress.entry(activity.id.clone()).or_default();
        detached_record(activity, progress, attempt, not_evaluable);
        self.last_feedback.clear();
        self.last_message = Some(progress.last_test_line());
        self.session = None;
        self.session_activity = None;
        true
    }
}

fn detached_record(
    activity: &Activity,
    progress: &mut ActivityProgress,
    attempt: TestAttempt,
    not_evaluable: bool,
) {
    let pending = activity.listening_pending();
    progress.test_attempt = Some(attempt);
    progress.listening_pending |= pending;
    progress.completion = if pending {
        Completion::TextCompletedListeningPending
    } else {
        Completion::Completed
    };
    if not_evaluable {
        progress.not_evaluable = progress.not_evaluable.saturating_add(1);
    }
}

impl ActivityProgress {
    fn last_test_line(&self) -> String {
        self.test_attempt.as_ref().map_or_else(
            || "未记录测试尝试".to_owned(),
            |attempt| attempt.line.clone(),
        )
    }
}
