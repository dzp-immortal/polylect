//! Linux terminal workshop for the polylect trainer.
//!
//! - `cargo run -p app-tui` — interactive workshop: pick a scenario,
//!   record, get a diagnosis, retry.
//! - `cargo run -p app-tui -- --fixture tests/fixtures/session.json`
//!   — render one fixture to 160x96 text and exit (G4 command).
//!
//! The fixture mode never opens the alternate screen, so it works over
//! SSH, in CI and in a pipe. The interactive mode needs a microphone.
//!
//! Practice content is compiled in, so a copied binary runs from any
//! directory; `--content`, `--templates`, `--lessons` and `--activities`
//! override it.

use std::path::PathBuf;
use std::process::ExitCode;

use app_tui::app::{run_interactive, App};
use app_tui::fixture::FixtureSession;
use app_tui::mic::Microphone;
use app_tui::render_fixture;

/// The practice content is embedded so a downloaded binary works on its
/// own, without a checkout and without a working-directory assumption.
/// Both files are generated GPL content; `app-tui` is GPL, so embedding
/// is allowed (HC-8).
const CONTENT: &str = include_str!("../data/content.tsv");
const TEMPLATES: &str = include_str!("../data/tone_templates.tsv");
const LESSONS: &str = include_str!("../data/lessons.tsv");
const ACTIVITIES: &str = include_str!("../data/activities.tsv");
const SCENARIOS: [&str; 6] = ["sc0001", "sc0002", "sc0003", "sc0004", "sc0005", "sc0006"];

struct Options {
    fixture: Option<PathBuf>,
    content: Option<PathBuf>,
    templates: Option<PathBuf>,
    lessons: Option<PathBuf>,
    activities: Option<PathBuf>,
}

fn parse_args() -> Result<Options, ExitCode> {
    let mut options = Options {
        fixture: None,
        content: None,
        templates: None,
        lessons: None,
        activities: None,
    };
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--fixture" => {
                let Some(path) = args.next() else {
                    eprintln!("--fixture needs a path");
                    return Err(ExitCode::FAILURE);
                };
                options.fixture = Some(PathBuf::from(path));
            }
            "--content" => {
                let Some(path) = args.next() else {
                    eprintln!("--content needs a path");
                    return Err(ExitCode::FAILURE);
                };
                options.content = Some(PathBuf::from(path));
            }
            "--templates" => {
                let Some(path) = args.next() else {
                    eprintln!("--templates needs a path");
                    return Err(ExitCode::FAILURE);
                };
                options.templates = Some(PathBuf::from(path));
            }
            "--lessons" => {
                let Some(path) = args.next() else {
                    eprintln!("--lessons needs a path");
                    return Err(ExitCode::FAILURE);
                };
                options.lessons = Some(PathBuf::from(path));
            }
            "--activities" => {
                let Some(path) = args.next() else {
                    eprintln!("--activities needs a path");
                    return Err(ExitCode::FAILURE);
                };
                options.activities = Some(PathBuf::from(path));
            }
            "--help" | "-h" => {
                println!("usage: polylect-tui [--fixture <session.json>]");
                println!(
                    "       polylect-tui [--content <path>] [--templates <path>] [--lessons <path>] [--activities <path>]"
                );
                println!("  --fixture     render one fixture to 160x96 text and exit");
                println!("  --content     override the embedded practice content");
                println!("  --templates   override the embedded tone templates");
                println!("  --lessons     override the embedded curriculum lessons");
                println!("  --activities  override the embedded curriculum activities");
                println!("  no args       start the interactive workshop");
                return Err(ExitCode::SUCCESS);
            }
            other => {
                eprintln!("unknown argument: {other}");
                return Err(ExitCode::FAILURE);
            }
        }
    }
    Ok(options)
}

fn main() -> ExitCode {
    let options = match parse_args() {
        Ok(options) => options,
        Err(code) => return code,
    };
    if let Some(path) = options.fixture {
        return fixture_mode(&path);
    }
    interactive_mode(
        options.content.as_deref(),
        options.templates.as_deref(),
        options.lessons.as_deref(),
        options.activities.as_deref(),
    )
}

fn read_or_embedded(path: Option<&std::path::Path>, embedded: &'static str) -> String {
    match path {
        None => embedded.to_owned(),
        Some(path) => match std::fs::read_to_string(path) {
            Ok(text) => text,
            Err(error) => {
                eprintln!("cannot read {}: {error}", path.display());
                String::new()
            }
        },
    }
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

fn interactive_mode(
    content_path: Option<&std::path::Path>,
    templates_path: Option<&std::path::Path>,
    lessons_path: Option<&std::path::Path>,
    activities_path: Option<&std::path::Path>,
) -> ExitCode {
    let content = read_or_embedded(content_path, CONTENT);
    if content.is_empty() {
        return ExitCode::FAILURE;
    }
    let templates = read_or_embedded(templates_path, TEMPLATES);
    if templates.is_empty() {
        return ExitCode::FAILURE;
    }
    let lessons = read_or_embedded(lessons_path, LESSONS);
    if lessons.is_empty() {
        return ExitCode::FAILURE;
    }
    let activities = read_or_embedded(activities_path, ACTIVITIES);
    if activities.is_empty() {
        return ExitCode::FAILURE;
    }
    let scenarios: Vec<String> = SCENARIOS.iter().map(|id| (*id).to_owned()).collect();
    let mut app = App::with_curriculum(
        &content,
        &templates,
        &lessons,
        &activities,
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
