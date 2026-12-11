//! Linux terminal workshop for the polylect trainer.
//!
//! - `cargo run -p app-tui` — interactive workshop: pick a scenario,
//!   record, get a diagnosis, retry.
//! - `cargo run -p app-tui -- --fixture tests/fixtures/session.json`
//!   — render one fixture to 160x96 text and exit (G4 command).
//!
//! The fixture mode never opens the alternate screen, so it works over
//! SSH, in CI and in a pipe. The interactive mode needs a microphone.

use std::path::PathBuf;
use std::process::ExitCode;

use app_tui::app::{run_interactive, App};
use app_tui::fixture::FixtureSession;
use app_tui::mic::Microphone;
use app_tui::render_fixture;

const CONTENT_PATH: &str = "app-tui/data/content.tsv";
const TEMPLATES_PATH: &str = "app-tui/data/tone_templates.tsv";
const SCENARIOS: [&str; 6] = ["sc0001", "sc0002", "sc0003", "sc0004", "sc0005", "sc0006"];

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
                println!("  no args    start the interactive workshop");
                return ExitCode::SUCCESS;
            }
            other => {
                eprintln!("unknown argument: {other}");
                return ExitCode::FAILURE;
            }
        }
    }
    if let Some(path) = fixture {
        return fixture_mode(&path);
    }
    interactive_mode()
}

fn fixture_mode(path: &PathBuf) -> ExitCode {
    let text = match std::fs::read_to_string(path) {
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

fn interactive_mode() -> ExitCode {
    let content = match std::fs::read_to_string(CONTENT_PATH) {
        Ok(text) => text,
        Err(error) => {
            eprintln!("cannot read {CONTENT_PATH}: {error}");
            return ExitCode::FAILURE;
        }
    };
    let templates = match std::fs::read_to_string(TEMPLATES_PATH) {
        Ok(text) => text,
        Err(error) => {
            eprintln!("cannot read {TEMPLATES_PATH}: {error}");
            return ExitCode::FAILURE;
        }
    };
    let scenarios: Vec<String> = SCENARIOS.iter().map(|id| (*id).to_owned()).collect();
    let mut app = App::new(
        &content,
        &templates,
        &scenarios,
        Box::new(Microphone::new()),
    );
    match run_interactive(&mut app) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("terminal error: {error}");
            ExitCode::FAILURE
        }
    }
}
