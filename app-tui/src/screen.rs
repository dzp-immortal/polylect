//! The workshop screen (T24).
//!
//! One attempt at a time: a header with the attempt id, skill and
//! target; the Braille canvas with pitch, energy and syllable
//! boundaries; and a footer that always names the next step. The screen
//! never shows a 0-100 score (PR19) and never exports SVG (PR20).

use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::style::{Color, Modifier, Style};
use ratatui::text::{Line, Span};
use ratatui::widgets::canvas::{Canvas, Line as CanvasLine, Points};
use ratatui::widgets::{Block, Paragraph};
use ratatui::Frame;

use crate::cando::PanelView;
use crate::fixture::{FixtureAttempt, FixtureSession};
use crate::geometry::{self, Curve};

/// What the footer says under the canvas.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NextStep {
    /// One sentence, learner-facing.
    pub text: String,
}

/// Render state for one attempt.
#[derive(Debug, Clone, PartialEq)]
pub struct Screen {
    /// Attempt being shown.
    pub attempt: FixtureAttempt,
    /// Total duration in seconds.
    pub total: f64,
    /// The next step line.
    pub next: NextStep,
}

impl Screen {
    /// Build the screen for one attempt of a session.
    #[must_use]
    pub fn for_attempt(session: &FixtureSession, attempt: &FixtureAttempt) -> Self {
        let total = session.duration().max(0.001);
        Self {
            attempt: attempt.clone(),
            total,
            next: NextStep {
                text: "看目标读一遍；当前无真人示范时按文本/合成哨自检，先只盯一个焦点。"
                    .to_owned(),
            },
        }
    }
}

/// Render a session header plus the canvas for one attempt.
pub fn render(frame: &mut Frame<'_>, session: &FixtureSession, screen: &Screen) {
    render_in(frame, frame.area(), session, screen);
}

/// Render the attempt screen inside `area`.
fn render_in(frame: &mut Frame<'_>, area: Rect, session: &FixtureSession, screen: &Screen) {
    let areas = Layout::vertical([
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Min(3),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .split(area);
    render_header(frame, areas[0], session, screen);
    render_canvas(frame, areas[1], areas[2], screen);
    render_footer(frame, areas[3], areas[4], screen);
}

/// Render the can-do map beside the attempt screen.
///
/// The map is a separate width column: the canvas keeps its full width
/// so a curve is still readable, and the map lists the six scenarios
/// with their short-board state (PR19, PR18).
pub fn render_with_map(
    frame: &mut Frame<'_>,
    session: &FixtureSession,
    screen: &Screen,
    view: &PanelView,
) {
    let columns =
        Layout::horizontal([Constraint::Min(100), Constraint::Length(58)]).split(frame.area());
    render(frame, session, screen);
    let area = columns[1];
    if area.width == 0 {
        return;
    }
    let mut lines: Vec<Line> = Vec::new();
    lines.push(Line::from(Span::styled(
        "can-do 地图",
        Style::default().add_modifier(Modifier::BOLD),
    )));
    for entry in &view.map.entries {
        lines.push(Line::from(format!(
            "{} {}  {}/{}",
            entry.name,
            entry.state().label(),
            entry.passed(),
            entry.components.len()
        )));
    }
    lines.push(Line::from(""));
    lines.push(Line::from(Span::styled(
        "可懂度面板",
        Style::default().add_modifier(Modifier::BOLD),
    )));
    if let Some(panel) = view.panels.first() {
        for line in panel.lines() {
            lines.push(Line::from(format!("· {line}")));
        }
    }
    frame.render_widget(Paragraph::new(lines).block(Block::bordered()), area);
}

fn render_header(frame: &mut Frame<'_>, area: Rect, session: &FixtureSession, screen: &Screen) {
    let line = Line::from(vec![
        Span::styled(
            format!(" {} ", session.id),
            Style::default().add_modifier(Modifier::BOLD),
        ),
        Span::raw(format!(
            "{}  {}  → {}",
            screen.attempt.id, screen.attempt.skill, screen.attempt.target
        )),
    ]);
    frame.render_widget(Paragraph::new(line), area);
}

fn render_canvas(frame: &mut Frame<'_>, title_area: Rect, area: Rect, screen: &Screen) {
    let title = format!(
        " 曲线 / 包络 / 音节边界   {} 个音节  {:.2} 秒 ",
        screen.attempt.segments.len(),
        screen.total
    );
    frame.render_widget(Paragraph::new(title), title_area);
    let curve = Curve::from_semitones(&pitch_samples(&screen.attempt), screen.total);
    let energy = geometry::energy_points(&screen.attempt.energy, screen.total);
    let lines = geometry::boundaries(
        &screen
            .attempt
            .segments
            .iter()
            .map(|segment| (segment.start, segment.end))
            .collect::<Vec<_>>(),
        screen.total,
    );
    let canvas = Canvas::default()
        .block(Block::bordered())
        .marker(ratatui::symbols::Marker::Braille)
        .x_bounds([0.0, f64::from(geometry::WIDTH - 1)])
        .y_bounds([0.0, f64::from(geometry::HEIGHT - 1)])
        .paint(move |context| {
            for pair in curve.points.windows(2) {
                context.draw(&CanvasLine {
                    x1: pair[0].x,
                    y1: pair[0].y,
                    x2: pair[1].x,
                    y2: pair[1].y,
                    color: Color::Cyan,
                });
            }
            if let Some(last) = curve.points.last() {
                context.draw(&Points::new(&[(last.x, last.y)], Color::Cyan));
            }
            for pair in energy.windows(2) {
                context.draw(&CanvasLine {
                    x1: pair[0].x,
                    y1: pair[0].y,
                    x2: pair[1].x,
                    y2: pair[1].y,
                    color: Color::DarkGray,
                });
            }
            for line in &lines {
                context.draw(&CanvasLine {
                    x1: line.x,
                    y1: 0.0,
                    x2: line.x,
                    y2: f64::from(geometry::HEIGHT - 1),
                    color: Color::Gray,
                });
            }
        });
    frame.render_widget(canvas, area);
}

fn render_footer(frame: &mut Frame<'_>, line_area: Rect, next_area: Rect, screen: &Screen) {
    let verdict = Line::from(vec![
        Span::styled(" 判定 ", Style::default().add_modifier(Modifier::BOLD)),
        Span::raw(format!(
            "{}（{} 个维度已评）",
            screen.attempt.expected,
            screen.attempt.segments.len()
        )),
    ]);
    frame.render_widget(Paragraph::new(verdict), line_area);
    let next = Line::from(vec![
        Span::styled(" 下一步 ", Style::default().fg(Color::Green)),
        Span::raw(screen.next.text.clone()),
    ]);
    frame.render_widget(Paragraph::new(next), next_area);
}

fn pitch_samples(attempt: &FixtureAttempt) -> Vec<Option<f64>> {
    // The fixture stores one value per syllable edge, so the drawn curve
    // interpolates across the syllable. Keeping this local means the
    // geometry stays a pure function of the attempt.
    let syllables = attempt.segments.len();
    let mut samples = Vec::with_capacity(syllables * 8);
    for syllable in 0..syllables {
        let start = attempt.observed[syllable * 2];
        let end = attempt.observed[syllable * 2 + 1];
        for step in 0..8_u32 {
            let ratio = f64::from(step) / 7.0;
            samples.push(Some(start + (end - start) * ratio));
        }
    }
    samples
}

#[cfg(test)]
mod tests {
    use super::*;

    fn attempt() -> FixtureAttempt {
        FixtureAttempt {
            id: "att-001".to_owned(),
            skill: "tone:YinPing:first".to_owned(),
            target: "交關".to_owned(),
            expected: crate::fixture::code_from_name("ToneContourWrong").expect("code"),
            observed: vec![5.4, 5.0, 1.2, 0.4, -2.1, -4.2],
            segments: vec![
                crate::fixture::Segment {
                    start: 0.0,
                    end: 0.42,
                    voiced: true,
                },
                crate::fixture::Segment {
                    start: 0.42,
                    end: 0.84,
                    voiced: true,
                },
                crate::fixture::Segment {
                    start: 0.84,
                    end: 1.26,
                    voiced: true,
                },
            ],
            energy: vec![0.12, 0.31, 0.58, 0.71, 0.66, 0.52, 0.44, 0.38, 0.29, 0.18],
        }
    }

    #[test]
    fn screen_header_names_attempt_and_target() {
        let session = FixtureSession {
            id: "sess-0001".to_owned(),
            content_version: "0.0.1".to_owned(),
            attempts: vec![attempt()],
        };
        let screen = Screen::for_attempt(&session, &attempt());
        assert_eq!(screen.attempt.id, "att-001");
        assert_eq!(screen.attempt.target, "交關");
        assert!(screen.total > 1.0);
    }

    #[test]
    fn screen_pitch_samples_cover_every_syllable() {
        let samples = pitch_samples(&attempt());
        assert_eq!(samples.len(), 3 * 8);
        assert!(samples.iter().all(Option::is_some));
        assert!((samples[0].unwrap_or_default() - 5.4).abs() < 1e-9);
        assert!((samples[samples.len() - 1].unwrap_or_default() + 4.2).abs() < 1e-9);
    }
}
