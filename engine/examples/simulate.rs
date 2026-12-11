//! Deterministic scheduler simulation for the G3 gate.
//!
//! Prints a JSON report so the Python tool in the private workspace can
//! render the early-efficiency and convergence summary without
//! reimplementing the policy.
//!
//! Usage: `cargo run -q -p engine --example simulate -- --seed 42 --sessions 1000`

use std::env;

use engine::policy::{run, SimulationConfig};

fn argument(name: &str, fallback: u64) -> u64 {
    let args: Vec<String> = env::args().collect();
    let mut index = 0;
    while index < args.len() {
        if args[index] == name {
            if let Some(value) = args.get(index + 1) {
                if let Ok(parsed) = value.parse::<u64>() {
                    return parsed;
                }
            }
        }
        index += 1;
    }
    fallback
}

fn main() {
    let config = SimulationConfig {
        seed: argument("--seed", 42),
        sessions: argument("--sessions", 1_000) as u32,
        ..SimulationConfig::default()
    };
    let report = run(&config);
    let session = |index: u32| -> String {
        match report.at(index) {
            Some(record) => format!(
                "{{\"session\": {}, \"attempts\": {}, \"minutes\": {:.2}, \"due_items\": {}, \
                 \"new_words\": {}, \"mean_mastery\": {:.4}, \"first_can_do\": {}, \
                 \"retention_checks\": {}, \"retention_passes\": {}, \"comprehension\": {}, \
                 \"repair\": {}}}",
                record.session,
                record.attempts,
                record.minutes,
                record.due_items,
                record.new_words,
                record.mean_mastery,
                record.first_can_do,
                record.retention_checks,
                record.retention_passes,
                record.comprehension,
                record.repair
            ),
            None => "null".to_owned(),
        }
    };
    println!(
        "{{\"seed\": {}, \"sessions\": {}, \"first_can_do_session\": {}, \
         \"words_introduced\": {}, \"backlog_sessions\": {}, \"sessions_with_backlog\": {}, \
         \"max_item_overdue\": {}, \"coverage_ok\": {}, \"final_mastery\": {:.4}, \
         \"tail_slope\": {:.6}, \"tail_stddev\": {:.6}, \"tail_mean\": {:.4}, \
         \"session_20\": {}, \"session_40\": {}}}",
        config.seed,
        config.sessions,
        report
            .first_can_do_session
            .map_or("null".to_owned(), |value| value.to_string()),
        report.words_introduced,
        report.backlog_sessions,
        report.sessions_with_backlog,
        report.max_item_overdue,
        report.coverage_ok,
        report.final_mastery,
        report.tail_slope(200),
        report.tail_stddev(200),
        report.tail_mean(200),
        session(20),
        session(40)
    );
}
