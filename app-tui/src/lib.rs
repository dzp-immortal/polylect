//! Linux terminal workshop for the polylect trainer.

pub mod app;
pub mod cando;
pub mod fixture;
pub mod flow;
pub mod geometry;
pub mod lesson;
pub mod mic;
pub mod screen;
pub mod session;

pub use app::{App, ScriptedRecorder, View};
pub use cando::{
    CanDoComponent, CanDoEntry, CanDoMap, CanDoState, ComprehensibilityResult,
    EvaluationConditions, IntelligibilityResult, PanelView, ReceptiveResult, ScenarioPanel,
    ScenarioRow,
};
pub use fixture::{FixtureAttempt, FixtureError, FixtureSession, Segment};
pub use geometry::{Curve, HEIGHT, WIDTH};
pub use screen::{render, Screen};

use ratatui::backend::TestBackend;
use ratatui::buffer::CellWidth;
use ratatui::Terminal;

/// Logical terminal size used by fixture mode (PR20).
pub const FIXTURE_WIDTH: u16 = 160;
/// Logical terminal height used by fixture mode (PR20).
pub const FIXTURE_HEIGHT: u16 = 96;

/// Render a fixture session to a `160x96` test buffer and return its text.
///
/// # Panics
///
/// Panics only if the in-memory terminal cannot allocate a buffer,
/// which cannot happen for the fixed 160x96 size.
#[must_use]
pub fn render_fixture(session: &FixtureSession) -> String {
    let backend = TestBackend::new(FIXTURE_WIDTH, FIXTURE_HEIGHT);
    let mut terminal = Terminal::new(backend).expect("test terminal");
    terminal
        .draw(|frame| {
            let screen = Screen::for_attempt(session, &session.attempts[0]);
            render(frame, session, &screen);
        })
        .expect("draw");
    let buffer = terminal.backend().buffer();
    let mut lines = Vec::with_capacity(FIXTURE_HEIGHT as usize);
    for row in 0..FIXTURE_HEIGHT {
        let mut line = String::new();
        let mut skip = 0_u16;
        for column in 0..FIXTURE_WIDTH {
            let Some(cell) = buffer.cell((column, row)) else {
                continue;
            };
            if skip > 0 {
                skip -= 1;
                continue;
            }
            line.push_str(cell.symbol());
            // A wide symbol occupies the next cell too; that cell is a
            // hidden placeholder, not a space.
            skip = cell.cell_width().saturating_sub(1);
        }
        lines.push(line.trim_end().to_owned());
    }
    lines.join("\n")
}

/// Render the attempt screen plus the can-do map to a `160x96` buffer.
///
/// This is the fixture-mode view that G4 screenshots come from.
///
/// # Panics
///
/// Panics only if the in-memory terminal cannot allocate a buffer.
#[must_use]
pub fn render_with_cando(
    session: &FixtureSession,
    screen: &Screen,
    view: &cando::PanelView,
) -> String {
    let backend = TestBackend::new(FIXTURE_WIDTH, FIXTURE_HEIGHT);
    let mut terminal = Terminal::new(backend).expect("test terminal");
    terminal
        .draw(|frame| screen::render_with_map(frame, session, screen, view))
        .expect("draw");
    let buffer = terminal.backend().buffer();
    let mut lines = Vec::with_capacity(FIXTURE_HEIGHT as usize);
    for row in 0..FIXTURE_HEIGHT {
        let mut line = String::new();
        let mut skip = 0_u16;
        for column in 0..FIXTURE_WIDTH {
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
