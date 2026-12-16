//! Interactive session loop (T25c prep).
//!
//! The app has course-first learning views plus the legacy scenario
//! picker, single-character practice and can-do map. Keys:
//!
//! - `j/k`, `l`/space — select/open a course lesson (course)
//! - `n/p`, `s`, `r` — next/previous activity, self-check, record (lesson)
//! - `1`..`6` — pick a scenario (legacy picker)
//! - `r` — record or re-record one take (legacy practice)
//! - `c` — cycle confidence gesture (practice)
//! - `p/n` — previous/next item (legacy practice)
//! - `t` — toggle the can-do map
//! - `d` — old single-character diagnostic entry
//! - `b` — back to course from any view
//! - `Esc` — step back (map/practice/picker -> previous screen)
//! - `q` — quit
//!
//! Recording is injected as a [`Recorder`], so the loop is testable.

use std::time::Duration;

use ratatui::backend::TestBackend;
use ratatui::crossterm;
use ratatui::Terminal;

use crate::cando::{
    map_from_scenarios, CanDoMap, CanDoState, ComprehensibilityResult, PanelView, ReceptiveResult,
    ScenarioPanel,
};
use crate::flow::Confidence;
use crate::geometry::Curve;
use crate::lesson::{Completion, LearningState};
use crate::session::{
    is_failure, parse_content, parse_templates, retest_line, target_line, PracticeItem, Recorder,
    RecorderError, Recording, Session, SessionPhase, Thresholds, ToneTemplate,
};

const DEFAULT_LESSONS: &str = include_str!("../data/lessons.tsv");
const DEFAULT_ACTIVITIES: &str = include_str!("../data/activities.tsv");

/// Which view is on screen.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum View {
    /// Course-first entry: units, lessons and progress.
    Course,
    /// One opened lesson and its activity steps.
    Lesson,
    /// Pick one of the six scenarios (old single-character diagnostic).
    Picker,
    /// Practice one item.
    Practice,
    /// The can-do map and intelligibility panel.
    Map,
}

/// The interactive application state.
pub struct App {
    /// Every content item.
    pub items: Vec<PracticeItem>,
    /// Tone templates.
    pub templates: Vec<ToneTemplate>,
    /// Scenario ids, in order.
    pub scenarios: Vec<String>,
    /// Currently selected scenario.
    pub scenario: String,
    /// Current view.
    pub view: View,
    /// Practice session, `None` until a scenario is picked.
    pub session: Option<Session>,
    /// Confidence gesture.
    pub confidence: Confidence,
    /// The recorder.
    pub recorder: Box<dyn Recorder>,
    /// can-do map.
    pub map: CanDoMap,
    /// Learning-mode course state (in memory only).
    pub learning: LearningState,
    /// View to return to after closing the map.
    pub map_return: View,
    /// Last recorder error, if any.
    pub error: Option<String>,
    /// Whether to quit.
    pub quit: bool,
}

impl App {
    /// Build the app from raw TSV text with the embedded curriculum.
    #[must_use]
    pub fn new(
        content: &str,
        templates: &str,
        scenarios: &[String],
        recorder: Box<dyn Recorder>,
    ) -> Self {
        Self::with_curriculum(
            content,
            templates,
            DEFAULT_LESSONS,
            DEFAULT_ACTIVITIES,
            scenarios,
            recorder,
        )
    }

    /// Build the app from explicit content and curriculum TSV text.
    #[must_use]
    pub fn with_curriculum(
        content: &str,
        templates: &str,
        lessons: &str,
        activities: &str,
        scenarios: &[String],
        recorder: Box<dyn Recorder>,
    ) -> Self {
        let items = parse_content(content);
        let templates = parse_templates(templates);
        let rows = scenario_rows(&items, &templates, scenarios);
        let map = map_from_scenarios(&rows, &[], &[]);
        Self {
            items,
            templates,
            scenarios: scenarios.to_vec(),
            scenario: scenarios.first().cloned().unwrap_or_default(),
            view: View::Course,
            session: None,
            confidence: Confidence::Medium,
            recorder,
            map,
            learning: LearningState::new(lessons, activities),
            map_return: View::Course,
            error: None,
            quit: false,
        }
    }

    /// Pick a scenario and start a session.
    pub fn pick(&mut self, scenario: &str) {
        scenario.clone_into(&mut self.scenario);
        let items = PracticeItem::in_scenario(&self.items, scenario);
        self.session = Some(Session::start(
            items,
            self.templates.clone(),
            Thresholds::default(),
        ));
        self.view = View::Practice;
    }

    /// Cycle the confidence gesture.
    pub fn cycle_confidence(&mut self) {
        self.confidence = match self.confidence {
            Confidence::Low => Confidence::Medium,
            Confidence::Medium => Confidence::High,
            Confidence::High => Confidence::Low,
        };
    }

    /// Open a lesson by index and switch to the lesson view.
    pub fn open_lesson(&mut self, index: usize) {
        if self.learning.open_lesson(index) {
            self.view = View::Lesson;
        }
    }

    /// Open a lesson by id and switch to the lesson view.
    pub fn open_lesson_by_id(&mut self, lesson_id: &str) -> bool {
        if self.learning.open_lesson_by_id(lesson_id) {
            self.view = View::Lesson;
            true
        } else {
            false
        }
    }

    fn toggle_map(&mut self) {
        if self.view == View::Map {
            self.view = self.map_return;
        } else {
            self.map_return = self.view;
            self.view = View::Map;
        }
    }

    /// Step back one screen (Esc). Returns whether the view changed.
    pub fn back(&mut self) -> bool {
        match self.view {
            View::Course => false,
            View::Lesson | View::Picker => {
                self.view = View::Course;
                true
            }
            View::Practice => {
                self.view = View::Picker;
                true
            }
            View::Map => {
                self.view = self.map_return;
                true
            }
        }
    }

    /// Handle one key.
    pub fn key(&mut self, key: char) {
        match key {
            'q' | 'Q' => {
                self.quit = true;
                return;
            }
            't' | 'T' => {
                self.toggle_map();
                return;
            }
            'd' | 'D' => {
                self.view = View::Picker;
                return;
            }
            'b' | 'B' => {
                self.view = View::Course;
                return;
            }
            'c' | 'C' => {
                self.cycle_confidence();
                return;
            }
            _ => {}
        }
        match self.view {
            View::Course => match key {
                'j' | 'J' => self.learning.next_lesson(),
                'k' | 'K' => self.learning.prev_lesson(),
                'l' | 'L' | ' ' if self.learning.open_selected_lesson() => {
                    self.view = View::Lesson;
                }
                _ => {}
            },
            View::Lesson => match key {
                'n' | 'N' => self.learning.next_activity(),
                'p' | 'P' => self.learning.prev_activity(),
                's' | 'S' => {
                    self.learning.complete_current();
                }
                'r' | 'R' => self.record_lesson(),
                _ => {}
            },
            View::Picker | View::Practice | View::Map => self.legacy_key(key),
        }
    }

    fn legacy_key(&mut self, key: char) {
        match key {
            '1'..='6' => {
                let index = key.to_digit(10).unwrap_or(1) as usize - 1;
                if let Some(scenario) = self.scenarios.get(index).cloned() {
                    self.pick(&scenario);
                }
            }
            'r' | 'R' => self.record(),
            'n' | 'N' => {
                if let Some(session) = &mut self.session {
                    session.advance();
                }
            }
            'p' | 'P' => {
                if let Some(session) = &mut self.session {
                    session.previous();
                }
            }
            _ => {}
        }
    }

    fn record_lesson(&mut self) {
        let recorded = self.learning.record_current(
            &self.items,
            &self.templates,
            self.recorder.as_mut(),
            self.confidence,
        );
        if recorded {
            self.error = None;
        }
    }

    fn record(&mut self) {
        let Some(session) = &mut self.session else {
            return;
        };
        let max = (session.expected_seconds() * 2.0).max(1.0);
        self.error = None;
        match self.recorder.record(max) {
            Ok(recording) => {
                if let Err(error) = session.submit(&recording, self.confidence) {
                    self.error = Some(format!("{error:?}"));
                }
            }
            Err(RecorderError { reason }) => self.error = Some(reason),
        }
    }

    /// The panel view built from the current session.
    #[must_use]
    pub fn panel(&self) -> PanelView {
        let panels: Vec<ScenarioPanel> = self
            .map
            .entries
            .iter()
            .map(|entry| {
                let active = entry.scenario == self.scenario;
                ScenarioPanel {
                    scenario: entry.scenario.clone(),
                    intelligibility: None,
                    comprehensibility: active.then_some(ComprehensibilityResult {
                        effort: 1,
                        asked_repeat: false,
                    }),
                    receptive: active.then_some(ReceptiveResult {
                        answers: Vec::new(),
                        comprehension: 0.0,
                        repairs: Vec::new(),
                        repaired: false,
                    }),
                    pronunciation: self
                        .session
                        .as_ref()
                        .filter(|_| active)
                        .and_then(Session::last_outcome)
                        .map(|outcome| outcome.verdict.primary),
                }
            })
            .collect();
        let rows = scenario_rows(&self.items, &self.templates, &self.scenarios);
        let assessed = self.assessment_rows();
        let map = map_from_scenarios(&rows, &assessed, &[]);
        PanelView::new(map, panels)
    }

    fn assessment_rows(&self) -> Vec<(String, Vec<crate::cando::ComponentRow>)> {
        if self.session.is_none() {
            return Vec::new();
        }
        let done = self
            .session
            .as_ref()
            .and_then(Session::last_outcome)
            .is_some_and(|outcome| !is_failure(outcome));
        let level = if done { Some(3_u8) } else { Some(1_u8) };
        vec![(
            self.scenario.clone(),
            vec![
                ("task_completion".to_owned(), 2, level),
                ("production_intelligibility".to_owned(), 2, level),
                ("fluency".to_owned(), 1, level),
                ("politeness".to_owned(), 1, level),
            ],
        )]
    }

    /// Draw one frame into a 160x96 buffer and return the text.
    ///
    /// # Panics
    ///
    /// Panics only if the in-memory terminal cannot be created.
    #[must_use]
    pub fn render(&self) -> String {
        let backend = TestBackend::new(160, 96);
        let mut terminal = Terminal::new(backend).expect("terminal");
        terminal.draw(|frame| self.draw(frame)).expect("draw");
        buffer_text(terminal.backend().buffer(), 160, 96)
    }

    /// Draw one frame.
    pub fn draw(&self, frame: &mut ratatui::Frame<'_>) {
        match self.view {
            View::Course => self.draw_course(frame),
            View::Lesson => self.draw_lesson(frame),
            View::Picker => self.draw_picker(frame),
            View::Practice => self.draw_practice(frame),
            View::Map => self.draw_map(frame),
        }
    }

    fn draw_course(&self, frame: &mut ratatui::Frame<'_>) {
        use ratatui::style::{Modifier, Style};
        use ratatui::text::{Line, Span};
        use ratatui::widgets::{Block, Paragraph, Wrap};
        let (overall_done, overall_total) = self.learning.overall_completion();
        let mut lines = vec![
            Line::from(Span::styled(
                "polylect 学习模式 — 课程优先入口",
                Style::default().add_modifier(Modifier::BOLD),
            )),
            Line::from(format!(
                "总进度：{overall_done}/{overall_total} 活动 · j/k 选课 · l/Enter 打开 · d 单字诊断 · t 地图 · q 退出"
            )),
            Line::from("无真人音频提示：文本回退只完成理解/自检，听力目标保持待补，不冒充听力训练。"),
            Line::from("用法：先看活动内容；无录音活动按 s 完成自检；带录音活动才按 r 录当前单字。"),
            Line::from("录音提示：正常出声、不要耳语；耳语没有稳定声调，会被拒评，不算失败。"),
            Line::from(""),
        ];
        let mut last_unit = String::new();
        for (index, lesson) in self.learning.curriculum.lessons.iter().enumerate() {
            if lesson.unit_id != last_unit {
                lines.push(Line::from(Span::styled(
                    format!("{}（{}）", lesson.unit_title, lesson.unit_id),
                    Style::default().add_modifier(Modifier::BOLD),
                )));
                if !lesson.can_do.trim().is_empty() {
                    lines.push(Line::from(format!("  can-do：{}", lesson.can_do)));
                }
                last_unit.clone_from(&lesson.unit_id);
            }
            let (done, total) = self.learning.lesson_completion(lesson);
            let marker = if index == self.learning.selected_lesson {
                "▶"
            } else {
                " "
            };
            let status = if total > 0 && done == total {
                "[x]"
            } else if done > 0 {
                "[~]"
            } else {
                "[ ]"
            };
            lines.push(Line::from(format!(
                "{} {} {} · {}/{} · 音频:{}",
                marker, status, lesson.title, done, total, lesson.audio_summary
            )));
        }
        lines.push(Line::from(""));
        if let Some(lesson) = self.learning.selected_lesson() {
            lines.push(Line::from(format!(
                "当前课：{}（{}）",
                lesson.title, lesson.id
            )));
            lines.push(Line::from(format!("目标：{}", lesson.objective)));
            let activities = self.learning.curriculum.activities_for(&lesson.id);
            if let Some(first) = activities.first() {
                lines.push(Line::from(format!(
                    "下一活动：{} · {} · 音频 {}",
                    first.title, first.objective, first.audio_status
                )));
            }
        }
        lines.push(Line::from(""));
        lines.push(Line::from(Span::styled(
            "can-do 地图",
            Style::default().add_modifier(Modifier::BOLD),
        )));
        let panel = self.panel();
        for entry in &panel.map.entries {
            lines.push(Line::from(format!(
                "  {} {} [{}] {}",
                entry.scenario,
                entry.name,
                entry.state().label(),
                entry.can_do
            )));
        }
        let paragraph = Paragraph::new(lines)
            .block(Block::bordered().title(" 课程 "))
            .wrap(Wrap { trim: true });
        frame.render_widget(paragraph, frame.area());
    }

    #[allow(clippy::too_many_lines)]
    fn draw_lesson(&self, frame: &mut ratatui::Frame<'_>) {
        use ratatui::style::{Modifier, Style};
        use ratatui::text::{Line, Span};
        use ratatui::widgets::{Block, Paragraph, Wrap};
        let Some(lesson) = self.learning.current_lesson() else {
            let paragraph = Paragraph::new("没有打开的课；按 b 返回课程列表。")
                .block(Block::bordered().title(" 学习模式 "));
            frame.render_widget(paragraph, frame.area());
            return;
        };
        let activities = self.learning.current_activities();
        let (lesson_done, lesson_total) = self.learning.lesson_completion(lesson);
        let (overall_done, overall_total) = self.learning.overall_completion();
        let mut lines = vec![
            Line::from(Span::styled(
                format!("{} / {}", lesson.unit_title, lesson.title),
                Style::default().add_modifier(Modifier::BOLD),
            )),
            Line::from(format!(
                "进度：{lesson_done}/{lesson_total} 活动 · 总进度 {overall_done}/{overall_total} · 音频汇总 {}",
                lesson.audio_summary
            )),
            Line::from(format!("课目标：{}", lesson.objective)),
            Line::from(format!("can-do：{}", lesson.can_do)),
            Line::from(""),
        ];
        if let Some(activity) = activities.get(self.learning.current_activity) {
            lines.push(Line::from(Span::styled(
                format!(
                    "活动 {}/{} · {} / {} / {}",
                    self.learning.current_activity + 1,
                    activities.len(),
                    activity.kind,
                    activity.strand,
                    activity.assessment_role
                ),
                Style::default().add_modifier(Modifier::BOLD),
            )));
            lines.push(Line::from(format!("标题：{}", activity.title)));
            lines.push(Line::from(format!("目标：{}", activity.objective)));
            lines.push(Line::from(format!("说明：{}", activity.instruction)));
            if let Some(target_id) = activity.practice_target_id.as_deref() {
                if let Some(item) = self.items.iter().find(|item| item.id == target_id) {
                    let target = [
                        item.hanzi.as_str(),
                        item.roman.as_str(),
                        item.gloss.as_str(),
                    ]
                    .into_iter()
                    .filter(|part| !part.trim().is_empty())
                    .collect::<Vec<_>>()
                    .join("  ");
                    lines.push(Line::from(format!(
                        "录音目标：{target}（声调 {}；当前只检查这个单字的声调）",
                        item.tone5
                    )));
                }
            }
            lines.push(Line::from("内容："));
            for part in activity
                .content
                .split(['；', '\n'])
                .map(str::trim)
                .filter(|part| !part.is_empty())
            {
                lines.push(Line::from(format!("  · {part}")));
            }
            let audio_line = match activity.audio_status.as_str() {
                "missing" => {
                    "音频：missing（无真人音频）— 文本回退；听力目标待补，不冒充听力训练".to_owned()
                }
                "synthetic_only" => {
                    "音频：synthetic_only（无真人音频，只有合成声调哨）— 不是真人示范；听力目标待补"
                        .to_owned()
                }
                other => format!("音频：{other}"),
            };
            lines.push(Line::from(audio_line));
            if !activity.fallback.trim().is_empty() {
                lines.push(Line::from(format!("回退：{}", activity.fallback)));
            }
            if activity.can_record() {
                if activity.is_test_mode() {
                    lines.push(Line::from(
                        "测试态：首次尝试记 Test，不即时给过程反馈或重试；重试另记练习；NotEvaluable 不计失败",
                    ));
                } else {
                    let target = activity.practice_target_id.as_deref().unwrap_or("");
                    lines.push(Line::from(format!(
                        "练习态录音（可选）：复用现有诊断与反馈；当前引擎只检查单字声调，目标 {target}，不是整句评分"
                    )));
                }
            } else {
                lines.push(Line::from(
                    "本活动不录音：按 s 完成自检（不生成掌握度 Attempt）",
                ));
            }
            let progress = self.learning.progress_for(&activity.id);
            let completion = progress.map_or(Completion::NotStarted, |value| value.completion);
            lines.push(Line::from(format!("本活动状态：{}", completion.label())));
            if let Some(progress) = progress {
                if let Some(attempt) = &progress.test_attempt {
                    lines.push(Line::from(format!("首次 Test：{}", attempt.line)));
                }
                if progress.practice_attempts > 0 {
                    lines.push(Line::from(format!(
                        "练习尝试：{}（重试另记练习 {} · NotEvaluable {}）",
                        progress.practice_attempts,
                        progress.practice_retries,
                        progress.not_evaluable
                    )));
                }
            }
        } else {
            lines.push(Line::from("（本课没有活动）"));
        }
        if let Some(message) = &self.learning.last_message {
            lines.push(Line::from(format!("提示：{message}")));
        }
        for feedback in &self.learning.last_feedback {
            lines.push(Line::from(feedback.clone()));
        }
        lines.push(Line::from(""));
        lines.push(Line::from(
            "n 下一活动 · p 上一活动 · s 完成自检 · r 录音/重录 · c 置信度 · b 返回课程 · t 地图 · q 退出",
        ));
        let paragraph = Paragraph::new(lines)
            .block(Block::bordered().title(" 学习模式 "))
            .wrap(Wrap { trim: true });
        frame.render_widget(paragraph, frame.area());
    }

    fn draw_picker(&self, frame: &mut ratatui::Frame<'_>) {
        use ratatui::style::{Modifier, Style};
        use ratatui::text::{Line, Span};
        use ratatui::widgets::{Block, Paragraph};
        let mut lines = vec![
            Line::from(Span::styled(
                "polylect 工作坊",
                Style::default().add_modifier(Modifier::BOLD),
            )),
            Line::from(""),
            Line::from("选一个场景（按 1–6），t 看 can-do 地图，b/Esc 返回课程，q 退出。"),
            Line::from(""),
        ];
        for (index, scenario) in self.scenarios.iter().enumerate() {
            let name = self
                .map
                .entries
                .iter()
                .find(|entry| &entry.scenario == scenario)
                .map(|entry| (entry.name.clone(), entry.state()));
            let (label, state) = name.unwrap_or_else(|| (scenario.clone(), CanDoState::Available));
            lines.push(Line::from(format!(
                "  {}  {}  [{}]",
                index + 1,
                label,
                state.label()
            )));
        }
        let paragraph = Paragraph::new(lines).block(Block::bordered());
        frame.render_widget(paragraph, frame.area());
    }

    fn draw_practice(&self, frame: &mut ratatui::Frame<'_>) {
        use ratatui::layout::{Constraint, Layout};
        use ratatui::style::{Modifier, Style};
        use ratatui::text::{Line, Span};
        use ratatui::widgets::{Block, Paragraph};
        let Some(session) = &self.session else {
            return;
        };
        let areas = Layout::vertical([
            Constraint::Length(1),
            Constraint::Length(1),
            Constraint::Min(8),
            Constraint::Length(6),
            Constraint::Length(1),
        ])
        .split(frame.area());
        let item = session.current();
        let title = item.map_or_else(|| "（无条目）".to_owned(), target_line);
        frame.render_widget(
            Paragraph::new(Line::from(vec![
                Span::styled(
                    format!("{}  ", self.scenario),
                    Style::default().add_modifier(Modifier::BOLD),
                ),
                Span::raw(title),
            ])),
            areas[0],
        );
        let gesture = format!(
            "录音/重录 r   置信度 c（{}）   上一条 p   下一条 n   地图 t   b 返回课程（Esc 返回场景选择）   q 退出",
            self.confidence.label()
        );
        frame.render_widget(Paragraph::new(gesture), areas[1]);
        render_practice_canvas(frame, areas[2], session);
        let lines = practice_feedback(session, self.error.as_deref());
        frame.render_widget(Paragraph::new(lines).block(Block::bordered()), areas[3]);
        let footer = format!(
            "第 {}/{} 条 · 连续失败 {}",
            session.index + 1,
            session.items.len(),
            session.streak
        );
        frame.render_widget(Paragraph::new(footer), areas[4]);
    }

    fn draw_map(&self, frame: &mut ratatui::Frame<'_>) {
        use ratatui::style::{Modifier, Style};
        use ratatui::text::{Line, Span};
        use ratatui::widgets::{Block, Paragraph};
        let panel = self.panel();
        let mut lines = vec![
            Line::from(Span::styled(
                "can-do 地图",
                Style::default().add_modifier(Modifier::BOLD),
            )),
            Line::from(""),
        ];
        for entry in &panel.map.entries {
            lines.push(Line::from(format!(
                "{}  {}  {}/{}  {}",
                entry.scenario,
                entry.name,
                entry.passed(),
                entry.components.len(),
                entry.state().label()
            )));
        }
        lines.push(Line::from(""));
        lines.push(Line::from(Span::styled(
            "可懂度面板（本次会话）",
            Style::default().add_modifier(Modifier::BOLD),
        )));
        for scenario_panel in &panel.panels {
            if scenario_panel.has_evidence() {
                for line in scenario_panel.lines() {
                    lines.push(Line::from(format!("· {line}")));
                }
            }
        }
        lines.push(Line::from(""));
        lines.push(Line::from("t 返回  b/Esc 返回课程  q 退出"));
        frame.render_widget(Paragraph::new(lines).block(Block::bordered()), frame.area());
    }
}

fn render_practice_canvas(
    frame: &mut ratatui::Frame<'_>,
    area: ratatui::layout::Rect,
    session: &Session,
) {
    use ratatui::style::Color;
    use ratatui::widgets::Block;
    let target = session.current_template().map_or_else(
        || Curve::from_semitones(&[], 1.0),
        |template| {
            Curve::from_semitones(
                &template
                    .median
                    .iter()
                    .map(|value| Some(*value))
                    .collect::<Vec<_>>(),
                1.0,
            )
        },
    );
    let observed = session.observed().map(|values| {
        Curve::from_semitones(
            &values.iter().map(|value| Some(*value)).collect::<Vec<_>>(),
            1.0,
        )
    });
    let canvas = ratatui::widgets::canvas::Canvas::default()
        .block(Block::bordered().title(" 目标（灰） / 你的曲线（青） "))
        .marker(ratatui::symbols::Marker::Braille)
        .x_bounds([0.0, f64::from(crate::geometry::WIDTH - 1)])
        .y_bounds([0.0, f64::from(crate::geometry::HEIGHT - 1)])
        .paint(move |context| {
            draw_curve(&mut *context, &target, Color::DarkGray);
            if let Some(observed) = &observed {
                draw_curve(&mut *context, observed, Color::Cyan);
            }
        });
    frame.render_widget(canvas, area);
}

fn practice_feedback(session: &Session, error: Option<&str>) -> Vec<ratatui::text::Line<'static>> {
    use ratatui::style::{Color, Modifier, Style};
    use ratatui::text::{Line, Span};
    let mut lines: Vec<Line<'static>> = Vec::new();
    match &session.phase {
        SessionPhase::Ready => lines.push(Line::from(
            "按 r 录音（正常出声，不要耳语）；录完可再按 r 重录当前字。",
        )),
        SessionPhase::Recording => lines.push(Line::from("录音中…")),
        SessionPhase::Refused { line, .. } => {
            lines.push(Line::from(Span::styled(
                line.clone(),
                Style::default().fg(Color::Yellow),
            )));
            lines.push(Line::from("这次不计掌握度；按 r 重录。"));
        }
        SessionPhase::Diagnosed { outcome, .. } => {
            lines.push(Line::from(Span::styled(
                outcome.verdict.scope_line(),
                Style::default().add_modifier(Modifier::BOLD),
            )));
            for message in &outcome.feedback.messages {
                lines.push(Line::from(format!(
                    "· {}：{} → {}",
                    message.kind.name(),
                    message.evidence,
                    message.next_action
                )));
            }
            lines.push(Line::from(format!(
                "下一步：{}（{}）",
                outcome.next_action,
                retest_line(outcome.verdict.primary)
            )));
        }
    }
    if let Some(error) = error {
        lines.push(Line::from(Span::styled(
            format!("录音失败：{error}"),
            Style::default().fg(Color::Red),
        )));
    }
    lines
}

fn draw_curve(
    context: &mut ratatui::widgets::canvas::Context<'_>,
    curve: &Curve,
    color: ratatui::style::Color,
) {
    use ratatui::widgets::canvas::{Line as CanvasLine, Points};
    for pair in curve.points.windows(2) {
        context.draw(&CanvasLine {
            x1: pair[0].x,
            y1: pair[0].y,
            x2: pair[1].x,
            y2: pair[1].y,
            color,
        });
    }
    if let Some(last) = curve.points.last() {
        context.draw(&Points::new(&[(last.x, last.y)], color));
    }
}

fn scenario_rows(
    items: &[PracticeItem],
    _templates: &[ToneTemplate],
    scenarios: &[String],
) -> Vec<crate::cando::ScenarioRow> {
    scenarios
        .iter()
        .enumerate()
        .map(|(index, scenario)| {
            let first = items
                .iter()
                .find(|item| &item.scenario == scenario)
                .map(|item| item.hanzi.clone())
                .unwrap_or_default();
            (
                scenario.clone(),
                format!("场景 {}", index + 1),
                format!("能完成 {first} 相关的场景任务"),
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

/// Convert a buffer to text.
#[must_use]
pub fn buffer_text(buffer: &ratatui::buffer::Buffer, width: u16, height: u16) -> String {
    use ratatui::buffer::CellWidth;
    let mut lines = Vec::with_capacity(height as usize);
    for row in 0..height {
        let mut line = String::new();
        let mut skip = 0_u16;
        for column in 0..width {
            let Some(cell) = buffer.cell((column, row)) else {
                continue;
            };
            if skip > 0 {
                skip -= 1;
                continue;
            }
            line.push_str(cell.symbol());
            skip = cell.cell_width().saturating_sub(1);
        }
        lines.push(line.trim_end().to_owned());
    }
    lines.join("\n")
}

/// A scripted recorder for tests: returns the given takes in order.
pub struct ScriptedRecorder {
    takes: std::cell::RefCell<std::collections::VecDeque<Recording>>,
}

impl ScriptedRecorder {
    /// Build from takes.
    #[must_use]
    pub fn new(takes: Vec<Recording>) -> Self {
        Self {
            takes: std::cell::RefCell::new(takes.into()),
        }
    }
}

impl Recorder for ScriptedRecorder {
    fn record(&mut self, _max_seconds: f64) -> Result<Recording, RecorderError> {
        self.takes
            .borrow_mut()
            .pop_front()
            .ok_or_else(|| RecorderError {
                reason: "no scripted take left".to_owned(),
            })
    }
}

/// Run the interactive loop on the real terminal.
///
/// # Errors
///
/// Returns the terminal or input error.
pub fn run_interactive(app: &mut App) -> std::io::Result<()> {
    use crossterm::event::{self, Event, KeyCode};
    let mut terminal = ratatui::init();
    let result = (|| loop {
        terminal.draw(|frame| app.draw(frame))?;
        if app.quit {
            break Ok(());
        }
        if event::poll(Duration::from_millis(250))? {
            if let Event::Key(key) = event::read()? {
                if let KeyCode::Char(character) = key.code {
                    app.key(character);
                }
                if key.code == KeyCode::Esc {
                    app.back();
                }
            }
        }
    })();
    ratatui::restore();
    result
}
