//! FFI surface tests (T26).
//!
//! These tests call the same functions Kotlin calls. They check the
//! seven-call surface, the PCM contract and — most importantly — that the
//! FFI path agrees with the TUI path on the shared fixture.
//!
//! Names are prefixed `ffi_` because the gate command runs
//! `cargo test -p engine-ffi ffi`.

use engine_ffi::{
    calibrate, call_count, content_version, diagnosis_codes, gate, measure, verdict, FfiDimension,
    FfiGate, FfiTemplate, FfiTone, FfiVerdict,
};

const FIXTURE: &str = include_str!("../../tests/fixtures/takes.tsv");

struct Row {
    id: String,
    tone: String,
    template: String,
    units: u32,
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

fn dimensions_clean(measurement: &engine_ffi::FfiMeasurement) -> bool {
    let contour_ok = measurement.distance <= 2.0;
    let register_ok = match measurement.register_shift {
        None => true,
        Some(shift) => shift.abs() <= 2.5,
    };
    let duration_ok = measurement.duration_wrong != Some(true);
    contour_ok && register_ok && duration_ok
}

fn rows() -> Vec<Row> {
    FIXTURE
        .lines()
        .skip(1)
        .map(|line: &str| {
            let columns: Vec<&str> = line.split('\t').collect();
            Row {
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
            }
        })
        .collect()
}

fn tones() -> Vec<FfiTone> {
    [
        ("YinPing", 1.0, false),
        ("YinQu", 1.0, false),
        ("YangQu", 1.0, false),
        ("YinShang", 1.0, false),
        ("YangPing", 1.0, false),
        ("YangShang", 1.0, false),
        ("YinRu", 0.5, true),
        ("YangRu", 0.5, true),
    ]
    .into_iter()
    .map(|(name, duration, checked)| FfiTone {
        name: name.to_owned(),
        duration,
        checked,
    })
    .collect()
}

#[test]
fn ffi_surface_has_seven_calls() {
    assert_eq!(call_count(), 7);
    assert_eq!(
        diagnosis_codes(),
        [
            "ToneContourWrong",
            "ToneRegisterWrong",
            "ToneTimingWrong",
            "EnteringMissing",
            "DurationWrong",
            "VoicingWrong",
            "NotEvaluable",
        ]
    );
    assert_eq!(content_version(), "0.0.1");
}

#[test]
fn ffi_odd_pcm_is_rejected() {
    let error = calibrate(vec![0, 1, 2], 16_000).expect_err("odd length");
    assert!(matches!(error, engine_ffi::FfiError::OddPcmLength));
}

#[test]
fn ffi_fixture_matches_the_tui_verdict() {
    let rows = rows();
    let calibration = calibrate(rows[0].pcm.clone(), rows[0].sample_rate).expect("calibration");
    for row in &rows {
        let template = FfiTemplate {
            id: row.template.clone(),
            units: row.units,
            median: row.median.clone(),
        };
        // The loose expectation is 1.0 s; checked tones are 0.5 s, and
        // the gate's 2.5x band is relative to that. Using 0.84 s for a
        // 0.5 s checked take would refuse every short checked sample.
        let expected_seconds =
            if row.template.starts_with("YinRu") || row.template.starts_with("YangRu") {
                0.5
            } else {
                0.84
            };
        match gate(row.pcm.clone(), row.sample_rate, expected_seconds).expect("gate") {
            FfiGate::Refused { refusal } => {
                assert!(row.refused, "{}: unexpected refusal {refusal:?}", row.id);
                let reason = match row.expected.as_str() {
                    "LowSnr" => "low_snr",
                    "Duration" => "duration",
                    other => panic!("{}: {other}", row.id),
                };
                assert_eq!(refusal.reason, reason, "{}", row.id);
                continue;
            }
            FfiGate::Evaluable => {}
        }
        let measurement = measure(
            row.pcm.clone(),
            row.sample_rate,
            template,
            row.tone.clone(),
            tones(),
            Some(calibration.clone()),
        )
        .expect("measure");
        let dimensions = vec![
            FfiDimension {
                name: "contour".to_owned(),
                score: Some(if measurement.distance <= 2.0 {
                    1.0
                } else {
                    (2.0 / measurement.distance).min(1.0)
                }),
                diagnosis: "ToneContourWrong".to_owned(),
            },
            FfiDimension {
                name: "register".to_owned(),
                score: measurement.register_shift.map(|shift| {
                    if shift.abs() <= 2.5 {
                        1.0
                    } else {
                        (2.5 / shift.abs()).min(1.0)
                    }
                }),
                diagnosis: "ToneRegisterWrong".to_owned(),
            },
            FfiDimension {
                name: "duration".to_owned(),
                score: Some(if measurement.duration_wrong == Some(true) {
                    0.5
                } else {
                    1.0
                }),
                diagnosis: "DurationWrong".to_owned(),
            },
        ];
        let FfiVerdict {
            primary, evaluated, ..
        } = verdict(dimensions).expect("verdict");
        // No triggered dimension also reports ToneContourWrong; the
        // fixture labels that case "pass".
        let clean = evaluated && dimensions_clean(&measurement);
        if row.expected == "pass" {
            assert!(clean, "{}: expected a clean take, got {primary}", row.id);
        } else {
            assert_eq!(primary, row.expected, "{}", row.id);
        }
    }
}

#[test]
fn ffi_unknown_code_is_rejected() {
    let error = verdict(vec![FfiDimension {
        name: "contour".to_owned(),
        score: Some(1.0),
        diagnosis: "NoSuchCode".to_owned(),
    }])
    .expect_err("unknown code");
    assert!(matches!(error, engine_ffi::FfiError::UnknownCode { .. }));
}

#[test]
fn ffi_unknown_dimension_is_rejected() {
    let error = verdict(vec![FfiDimension {
        name: "vibes".to_owned(),
        score: Some(1.0),
        diagnosis: "ToneContourWrong".to_owned(),
    }])
    .expect_err("unknown dimension");
    assert!(matches!(
        error,
        engine_ffi::FfiError::UnknownDimension { .. }
    ));
}
