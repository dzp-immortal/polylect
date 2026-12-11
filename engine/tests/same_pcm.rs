//! Cross-platform take fixture and pipeline invariants (PR20, T26).
//!
//! The same PCM must give the same verdict on the TUI and on Android.
//! Both replay `engine/tests/fixtures/takes.tsv`, so this test is the
//! shared contract: if the fixture and the pipeline disagree, the gate
//! fails here rather than in one client only.
//!
//! Names are prefixed `same_pcm_` because the gate command
//! `cargo test -p engine same_pcm` filters by test name, not by file.

use engine::analysis::{
    calibrate_take, dimensions, measure, quality_gate, take_from_pcm16, Take, Template, Thresholds,
};
use engine::measurement::f0::estimate;
use engine::measurement::refusal::Verdict;
use engine::scoring::diagnose::aggregate;
use engine::scoring::duration::{from_inventory, DurationModel};

const FIXTURE: &str = include_str!("fixtures/takes.tsv");

struct Row {
    id: String,
    tone: String,
    template: String,
    units: usize,
    median: Vec<f64>,
    sample_rate: u32,
    expected: String,
    refused: bool,
    pcm: Vec<u8>,
}

fn parse_hex(text: &str) -> Vec<u8> {
    text.as_bytes()
        .chunks(2)
        .map(|pair| {
            let high = (pair[0] as char).to_digit(16).expect("hex");
            let low = (pair[1] as char).to_digit(16).expect("hex");
            (high * 16 + low) as u8
        })
        .collect()
}

fn rows() -> Vec<Row> {
    let mut out = Vec::new();
    for line in FIXTURE.lines().skip(1) {
        let columns: Vec<&str> = line.split('\t').collect();
        assert_eq!(columns.len(), 10, "fixture row width: {line}");
        out.push(Row {
            id: columns[0].to_owned(),
            tone: columns[1].to_owned(),
            template: columns[2].to_owned(),
            units: columns[3].parse().expect("units"),
            median: columns[4]
                .split(',')
                .map(|value| value.parse().expect("median"))
                .collect(),
            sample_rate: columns[5].parse().expect("rate"),
            expected: columns[6].to_owned(),
            refused: columns[8] == "1",
            pcm: parse_hex(columns[9]),
        });
    }
    out
}

fn model() -> DurationModel {
    let mut per_tone = std::collections::BTreeMap::new();
    for tone in [
        "YinPing",
        "YinQu",
        "YangQu",
        "YinRu",
        "YangRu",
        "YinShang",
        "YangPing",
        "YangShang",
    ] {
        let checked = matches!(tone, "YinRu" | "YangRu");
        per_tone.insert(tone.to_owned(), if checked { 0.5 } else { 1.0 });
    }
    from_inventory(&per_tone, &["YinRu".to_owned(), "YangRu".to_owned()]).expect("model")
}

/// The speaker calibration both clients use: the first fixture's take.
fn calibration(rows: &[Row]) -> engine::measurement::normalize::Calibration {
    let first = rows.first().expect("fixture");
    let take = take_from_pcm16(&first.pcm, first.sample_rate).expect("pcm");
    calibrate_take(&take).expect("calibration")
}

fn verdict(row: &Row, calibration: &engine::measurement::normalize::Calibration) -> (String, bool) {
    let take = take_from_pcm16(&row.pcm, row.sample_rate).expect("pcm");
    let template = Template {
        id: row.template.clone(),
        units: row.units,
        median: row.median.clone(),
    };
    let track = estimate(&take.samples, take.sample_rate).ok().flatten();
    let expected_s = model().expected(&row.tone).expect("tone").max(0.42);
    if let Verdict::Refused(reason) = quality_gate(&take, track.as_ref(), expected_s) {
        return (format!("{:?}", reason.reason), false);
    }
    let measurement =
        measure(&take, &template, &model(), &row.tone, Some(calibration)).expect("measure");
    let aggregate = aggregate(&dimensions(&measurement, Thresholds::default()));
    if aggregate.evaluated && aggregate.weakest.is_none() {
        return ("pass".to_owned(), false);
    }
    (aggregate.primary.to_string(), true)
}

#[test]
fn same_pcm_fixture_replays_to_the_same_verdict() {
    let rows = rows();
    let calibration = calibration(&rows);
    for row in &rows {
        let (code, failed) = verdict(row, &calibration);
        assert_eq!(code, row.expected, "{}: {}", row.id, row.expected);
        assert_eq!(
            failed,
            !row.expected.eq("pass") && !row.refused,
            "{}: failure flag",
            row.id
        );
    }
}

#[test]
fn same_pcm_fixture_covers_pass_and_failure() {
    let rows = rows();
    let calibration = calibration(&rows);
    let codes: Vec<String> = rows
        .iter()
        .map(|row| verdict(row, &calibration).0)
        .collect();
    assert!(codes.iter().any(|code| code == "pass"), "a clean take");
    assert!(
        codes.iter().any(|code| code == "ToneContourWrong"),
        "a contour error"
    );
    assert!(
        codes.iter().any(|code| code == "ToneRegisterWrong"),
        "a register error"
    );
    assert!(
        codes.iter().any(|code| code == "DurationWrong"),
        "a duration error"
    );
    assert!(rows.iter().any(|row| row.refused), "a refusal");
}

#[test]
fn same_pcm_pcm16_round_trips() {
    let samples = [0.0_f32, 0.5, -0.5, 0.999];
    let take = Take {
        samples: samples.to_vec(),
        sample_rate: 16_000,
    };
    let bytes = take.to_pcm16();
    let back = take_from_pcm16(&bytes, 16_000).expect("pcm");
    assert_eq!(back.samples.len(), samples.len());
    for (left, right) in samples.iter().zip(&back.samples) {
        assert!((left - right).abs() < 1e-3, "{left} vs {right}");
    }
}

#[test]
fn same_pcm_rejects_an_odd_byte_count() {
    assert!(take_from_pcm16(&[0, 1, 2], 16_000).is_none());
}
