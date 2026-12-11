//! Evaluation-split tests (PR22, D33, D70, HC-13).

use engine::scoring::eval_sets::{expected_for, EvalSetError, EvalSets, Split};
use engine::scoring::perturbation::ScoreThresholds;
use engine::scoring::DiagnosisCode;

const DEVELOPMENT: &str = include_str!("eval/development.tsv");
const FROZEN: &str = include_str!("eval/frozen.tsv");
const TRANSFER: &str = include_str!("eval/transfer.tsv");

fn sets() -> EvalSets {
    EvalSets::build(DEVELOPMENT, FROZEN, TRANSFER).expect("split files")
}

#[test]
fn eval_sets_have_exact_split_sizes() {
    let sets = sets();
    assert_eq!(sets.development.len(), 40, "40 development");
    assert_eq!(sets.frozen.len(), 20, "20 frozen");
    assert_eq!(sets.transfer.len(), 20, "20 transfer");
    assert_eq!(
        sets.development.len() + sets.frozen.len() + sets.transfer.len(),
        80
    );
}

#[test]
fn eval_sets_cover_four_synthetic_variants() {
    let sets = sets();
    for split in Split::ALL {
        let variants: std::collections::BTreeSet<&str> = sets
            .split(split)
            .iter()
            .map(|sample| sample.variant.as_str())
            .collect();
        assert_eq!(variants.len(), 5, "clean plus four negatives in {split:?}");
        assert!(variants.contains("clean"));
        assert!(
            !variants.contains("splice"),
            "splice is real-audio only (D70)"
        );
    }
}

#[test]
fn eval_sets_labels_match_the_contract() {
    assert_eq!(expected_for("clean"), Some(None));
    assert_eq!(
        expected_for("f0_resynthesis-high"),
        Some(Some(DiagnosisCode::ToneRegisterWrong))
    );
    assert_eq!(
        expected_for("time_stretch"),
        Some(Some(DiagnosisCode::DurationWrong))
    );
    assert_eq!(
        expected_for("de_check"),
        Some(Some(DiagnosisCode::EnteringMissing))
    );
    assert_eq!(expected_for("not_a_variant"), None);
}

#[test]
fn eval_sets_are_grouped_by_template_not_by_result() {
    let sets = sets();
    let counts_per_template = sets
        .development
        .iter()
        .filter(|sample| sample.template == "YinPing-2")
        .count();
    assert_eq!(
        counts_per_template, 5,
        "every variant of a template stays together"
    );
    let mut templates: Vec<String> = sets
        .development
        .iter()
        .map(|sample| sample.template.clone())
        .collect();
    templates.sort();
    templates.dedup();
    assert_eq!(templates.len(), 8, "8 templates x 5 samples = 40");
    for template in &templates {
        assert!(
            !sets
                .frozen
                .iter()
                .any(|sample| &sample.template == template),
            "{template} leaked into frozen"
        );
        assert!(
            !sets
                .transfer
                .iter()
                .any(|sample| &sample.template == template),
            "{template} leaked into transfer"
        );
    }
    let frozen_templates: std::collections::BTreeSet<&str> = sets
        .frozen
        .iter()
        .map(|sample| sample.template.as_str())
        .collect();
    assert_eq!(frozen_templates.len(), 4, "4 templates x 5 samples = 20");
    let transfer_templates: std::collections::BTreeSet<&str> = sets
        .transfer
        .iter()
        .map(|sample| sample.template.as_str())
        .collect();
    assert_eq!(transfer_templates.len(), 4, "4 templates x 5 samples = 20");
    for template in &frozen_templates {
        assert!(
            !transfer_templates.contains(template),
            "{template} is in both frozen and transfer"
        );
    }
}

#[test]
fn eval_sets_reject_a_wrong_size() {
    let short: String = DEVELOPMENT
        .lines()
        .filter(|line| !line.starts_with("YinPing-2"))
        .collect::<Vec<&str>>()
        .join("\n");
    let error = EvalSets::build(&short, FROZEN, TRANSFER).expect_err("short split");
    assert!(
        matches!(
            error,
            EvalSetError::WrongSize {
                split: "development",
                got: 35,
                expected: 40
            }
        ),
        "{error:?}"
    );
}

fn frozen_template() -> String {
    EvalSets::build(DEVELOPMENT, FROZEN, TRANSFER)
        .expect("split files")
        .frozen[0]
        .template
        .clone()
}

#[test]
fn eval_sets_reject_a_template_in_two_splits() {
    // Swap one development template id for a frozen one without changing
    // the row count, so only the cross-split guard can catch it.
    let intruder = frozen_template();
    let mut replaced = false;
    let rows: Vec<String> = DEVELOPMENT
        .lines()
        .map(|line| {
            if !replaced && !line.starts_with('#') && !line.starts_with(&intruder) {
                replaced = true;
                let mut columns: Vec<&str> = line.split('\t').collect();
                columns[0] = &intruder;
                columns.join("\t")
            } else {
                line.to_owned()
            }
        })
        .collect();
    let bad = rows.join("\n");
    let error = EvalSets::build(&bad, FROZEN, TRANSFER).expect_err("cross split");
    assert!(
        matches!(error, EvalSetError::CrossSplit { ref template } if template == &intruder),
        "{error:?}"
    );
}

#[test]
fn eval_sets_reject_a_wrong_label() {
    let bad: String = DEVELOPMENT.replacen(
        "YinPing-1\t1\tclean\t-\t",
        "YinPing-1\t1\tclean\tToneRegisterWrong\t",
        1,
    );
    let error = EvalSets::build(&bad, FROZEN, TRANSFER);
    assert!(
        matches!(error, Err(EvalSetError::BadExpected { .. })),
        "{error:?}"
    );
}

#[test]
fn eval_sets_development_meets_the_three_column_bars() {
    let report = sets().score(Split::Development, ScoreThresholds::default());
    assert!(
        report.positive_rate() >= 0.95,
        "positives {}",
        report.positive_rate()
    );
    assert!(
        report.negative_rate() >= 0.80,
        "negatives {}",
        report.negative_rate()
    );
    assert!(
        report.localisation_rate() >= 0.90,
        "localisation {}",
        report.localisation_rate()
    );
}

#[test]
fn eval_sets_frozen_and_transfer_meet_the_bars() {
    let sets = sets();
    for split in [Split::Frozen, Split::Transfer] {
        let report = sets.score(split, ScoreThresholds::default());
        assert!(
            report.positive_rate() >= 0.95,
            "{split:?} positives {}",
            report.positive_rate()
        );
        assert!(
            report.negative_rate() >= 0.80,
            "{split:?} negatives {}",
            report.negative_rate()
        );
        assert!(
            report.localisation_rate() >= 0.90,
            "{split:?} localisation {}",
            report.localisation_rate()
        );
    }
}

fn fnv1a64(text: &str) -> u64 {
    let mut digest: u64 = 0xCBF2_9CE4_8422_2325;
    for byte in text.as_bytes() {
        digest ^= u64::from(*byte);
        digest = digest.wrapping_mul(0x0000_0100_0000_01B3);
    }
    digest
}

#[test]
fn eval_sets_frozen_fingerprint_is_stable() {
    // The fingerprint file is what a tuning script compares against
    // before it is allowed to read the frozen split (HC-13). A content
    // edit changes the FNV-1a digest and fails this test.
    let fingerprints = include_str!("eval/fingerprints.txt");
    for (name, content) in [
        ("development.tsv", DEVELOPMENT),
        ("frozen.tsv", FROZEN),
        ("transfer.tsv", TRANSFER),
    ] {
        let line = fingerprints
            .lines()
            .find(|line| line.starts_with(&format!("{name} ")))
            .unwrap_or_else(|| panic!("{name}: fingerprint"));
        let recorded = line
            .split_whitespace()
            .find_map(|token| token.strip_prefix("fnv1a64="))
            .unwrap_or_else(|| panic!("{name}: fnv1a64"));
        let expected = format!("{:016x}", fnv1a64(content));
        assert_eq!(recorded, expected, "{name}: frozen content changed");
    }
}
fn rust_files(root: &std::path::Path, out: &mut Vec<std::path::PathBuf>) {
    let Ok(entries) = std::fs::read_dir(root) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            rust_files(&path, out);
        } else if path.extension().is_some_and(|ext| ext == "rs") {
            out.push(path);
        }
    }
}

#[test]
fn eval_sets_frozen_is_not_read_outside_the_report() {
    // HC-13: only the evaluation report module may name the frozen and
    // transfer splits. Any tuning code that starts reading them is a
    // silent gate breach, so this test fails on the file that adds it.
    let manifest = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let mut files = Vec::new();
    rust_files(&manifest.join("src"), &mut files);
    assert_ne!(files.len(), 0, "engine source files found");
    for file in files {
        let name = file
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("");
        let text = std::fs::read_to_string(&file).unwrap_or_default();
        if name == "eval_sets.rs" {
            continue;
        }
        assert!(
            !text.contains("frozen.tsv") && !text.contains("transfer.tsv"),
            "{} reads a protected split; only the evaluation report may (HC-13)",
            file.display()
        );
    }
}
