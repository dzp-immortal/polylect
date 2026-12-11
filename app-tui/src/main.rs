//! Linux terminal workshop for the polylect trainer.
//!
//! Two ways to run:
//!
//! - `cargo run -p app-tui` — render the fixture session and exit.
//! - `cargo run -p app-tui -- --fixture tests/fixtures/session.json`
//!   — render one fixture session to stdout and exit; this is the G4
//!   command and also what the screenshots come from.
//!
//! The fixture mode never touches the terminal's alternate screen, so it
//! works over SSH, in CI and in a pipe. The interactive event loop lands
//! with T25; this task only proves the canvas.

use std::path::PathBuf;
use std::process::ExitCode;

use app_tui::fixture::FixtureSession;
use app_tui::render_fixture;

const SESSION_PATH: &str = "tests/fixtures/session.json";

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    let mut fixture: Option<PathBuf> = None;
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--fixture" => {
                let Some(path) = args.next() else {
                    eprintln!("--fixture needs a path");
                    return ExitCode::FAILURE;
                };
                fixture = Some(PathBuf::from(path));
            }
            "--help" | "-h" => {
                println!("usage: app-tui [--fixture <session.json>]");
                println!("  --fixture  render one fixture to 160x96 text and exit");
                return ExitCode::SUCCESS;
            }
            other => {
                eprintln!("unknown argument: {other}");
                return ExitCode::FAILURE;
            }
        }
    }
    let path = fixture.unwrap_or_else(|| PathBuf::from(SESSION_PATH));
    let text = match std::fs::read_to_string(&path) {
        Ok(text) => text,
        Err(error) => {
            eprintln!("cannot read {}: {error}", path.display());
            return ExitCode::FAILURE;
        }
    };
    let session = match FixtureSession::parse(&text) {
        Ok(session) => session,
        Err(error) => {
            eprintln!("{}: {error}", path.display());
            return ExitCode::FAILURE;
        }
    };
    println!("{}", render_fixture(&session));
    ExitCode::SUCCESS
}
