//! Generate the cross-platform take fixture (PR20, T26/T27).
//!
//! `engine/tests/fixtures/takes.tsv` is the single source of truth for
//! "same PCM, same verdict": the TUI test, the FFI test and the Android
//! instrumented test replay the same bytes and must produce the same
//! diagnosis.
//!
//! The PCM is 16-bit mono little-endian, because that is exactly what
//! Android `AudioRecord` returns (`VOICE_RECOGNITION`, mono, PCM16).
//!
//! Run from the repository root, then commit the file:
//!
//! ```text
//! cargo run -p engine --example take_fixture
//! ```
//!
//! Every expectation is asserted while generating: if the pipeline
//! disagrees, this fails instead of silently rewriting the expectation.

use std::fmt::Write as _;
use std::path::Path;

use engine::analysis::{
    calibrate_take, dimensions, measure, quality_gate, Take, Template, Thresholds,
};
use engine::measurement::f0::estimate;
use engine::measurement::normalize::Calibration;
use engine::measurement::refusal::Verdict;
use engine::measurement::whistle::render;
use engine::scoring::diagnose::aggregate;
use engine::scoring::duration::{from_inventory, DurationModel};

const SAMPLE_RATE: u32 = 16_000;
const FIXTURE: &str = "engine/tests/fixtures/takes.tsv";
const LEAD: usize = 4_800;
const NOISE: f32 = 0.0005;

/// One fixture case, declared before generation.
struct Case {
    id: &'static str,
    tone: &'static str,
    template: &'static str,
    template_curve: Vec<f64>,
    take_curve: Vec<f64>,
    seconds: f64,
    expected: &'static str,
    refused: bool,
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

/// Deterministic white noise, so the fixture is reproducible.
struct Noise(u32);

impl Noise {
    fn next(&mut self) -> f32 {
        self.0 = self.0.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        (self.0 >> 8) as f32 / 16_777_215.0 * 2.0 - 1.0
    }
}

/// Render a curve, repeat or trim it to `seconds`, and pad with a quiet
/// lead and tail. Real recordings always contain a little silence.
fn synthesise(curve: &[f64], seconds: f64, level: f32) -> Take {
    let units = curve.len() / 2;
    let whistle = render(curve, units, SAMPLE_RATE, 200.0).expect("whistle");
    let want = (seconds * f64::from(SAMPLE_RATE)) as usize;
    let mut samples = vec![0.0_f32; LEAD];
    let mut filled = 0;
    let mut noise = Noise(7);
    while filled < want {
        let take = (want - filled).min(whistle.samples.len());
        for sample in &whistle.samples[..take] {
            samples.push(sample + noise.next() * level);
        }
        filled += take;
    }
    for _ in 0..LEAD {
        samples.push(noise.next() * level);
    }
    Take {
        samples,
        sample_rate: SAMPLE_RATE,
    }
}

fn pcm16(samples: &[f32]) -> Vec<u8> {
    let mut out = Vec::with_capacity(samples.len() * 2);
    for sample in samples {
        let value = (sample.clamp(-1.0, 1.0) * 32_767.0).round() as i16;
        out.extend_from_slice(&value.to_le_bytes());
    }
    out
}

fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        write!(out, "{byte:02x}").expect("write");
    }
    out
}

fn classify(take: &Take, case: &Case, calibration: &Calibration) -> (String, bool) {
    let template = Template {
        id: case.template.to_owned(),
        units: case.template_curve.len() / 2,
        median: case.template_curve.clone(),
    };
    let track = estimate(&take.samples, take.sample_rate).ok().flatten();
    let expected_s = model().expected(case.tone).expect("tone").max(0.42);
    if let Verdict::Refused(reason) = quality_gate(take, track.as_ref(), expected_s) {
        return (format!("{:?}", reason.reason), true);
    }
    let measurement =
        measure(take, &template, &model(), case.tone, Some(calibration)).expect("measure");
    let aggregate = aggregate(&dimensions(&measurement, Thresholds::default()));
    // The engine has no "clean" variant: a pass is an evaluated item
    // with no triggered dimension. The fixture names that case "pass".
    let code = if aggregate.evaluated && aggregate.weakest.is_none() {
        "pass".to_owned()
    } else {
        aggregate.primary.to_string()
    };
    (code, aggregate.evaluated && aggregate.weakest.is_some())
}

fn cases() -> Vec<Case> {
    let flat = vec![0.0, 0.0, 0.0, 0.0];
    let inverted = vec![5.0, 5.0, -5.0, -5.0];
    let rising = vec![6.0, 0.0];
    let raise = vec![7.0, 7.0];
    let yinru = vec![3.0, 4.0];
    vec![
        Case {
            id: "pass-flat-2",
            tone: "YinPing",
            template: "YinPing-2",
            template_curve: flat.clone(),
            take_curve: flat.clone(),
            seconds: 0.84,
            expected: "pass",
            refused: false,
        },
        Case {
            id: "pass-rising-1",
            tone: "YinPing",
            template: "YinPing-1",
            template_curve: rising.clone(),
            take_curve: rising.clone(),
            seconds: 0.42,
            expected: "pass",
            refused: false,
        },
        Case {
            id: "contour-inverted-2",
            tone: "YinPing",
            template: "YinPing-2",
            template_curve: flat.clone(),
            take_curve: inverted.clone(),
            seconds: 0.84,
            expected: "ToneContourWrong",
            refused: false,
        },
        Case {
            id: "register-high-1",
            tone: "YinPing",
            template: "YinPing-1",
            template_curve: flat[..2].to_vec(),
            take_curve: raise.clone(),
            seconds: 0.42,
            expected: "ToneRegisterWrong",
            refused: false,
        },
        Case {
            id: "pass-yinru-1",
            tone: "YinRu",
            template: "YinRu-1",
            template_curve: yinru.clone(),
            take_curve: yinru.clone(),
            seconds: 0.25,
            expected: "pass",
            refused: false,
        },
        Case {
            id: "duration-yinru-1",
            tone: "YinRu",
            template: "YinRu-1",
            template_curve: yinru.clone(),
            take_curve: yinru.clone(),
            seconds: 0.60,
            expected: "DurationWrong",
            refused: false,
        },
        // For a loose tone the refusal gate (2.5x) fires before the
        // DurationWrong band can, so the honest expectation is a refusal;
        // reachable DurationWrong is checked-tone only (see D71).
        Case {
            id: "long-loose-2-refused",
            tone: "YinPing",
            template: "YinPing-2",
            template_curve: flat,
            take_curve: vec![0.0, 0.0, 0.0, 0.0],
            seconds: 2.60,
            expected: "Duration",
            refused: true,
        },
        Case {
            id: "silence-refused",
            tone: "YinPing",
            template: "YinPing-2",
            template_curve: vec![0.0, 0.0, 0.0, 0.0],
            take_curve: vec![0.0, 0.0, 0.0, 0.0],
            seconds: 0.84,
            expected: "LowSnr",
            refused: true,
        },
    ]
}

fn main() {
    let calibration_take = synthesise(&[0.0, 0.0, 0.0, 0.0], 0.84, NOISE);
    let calibration = calibrate_take(&calibration_take).expect("calibration");

    let mut rows = vec![
        "id\ttone\ttemplate\tunits\tmedian\tsample_rate\texpected\tfailure\trefused\tpcm16hex"
            .to_owned(),
    ];
    let all = cases();
    for case in &all {
        let take = if case.id.starts_with("silence") {
            Take {
                samples: vec![0.0; (case.seconds * f64::from(SAMPLE_RATE)) as usize],
                sample_rate: SAMPLE_RATE,
            }
        } else {
            synthesise(&case.take_curve, case.seconds, NOISE)
        };
        let (code, failed) = classify(&take, case, &calibration);
        assert_eq!(code, case.expected, "{}: pipeline says {code}", case.id);
        assert_eq!(
            failed,
            !case.expected.eq("pass") || case.refused,
            "{}",
            case.id
        );
        let median: Vec<String> = case
            .template_curve
            .iter()
            .map(|value| format!("{value}"))
            .collect();
        rows.push(format!(
            "{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
            case.id,
            case.tone,
            case.template,
            case.template_curve.len() / 2,
            median.join(","),
            SAMPLE_RATE,
            case.expected,
            u8::from(!case.expected.eq("pass")),
            u8::from(case.refused),
            hex(&pcm16(&take.samples))
        ));
    }
    let text = rows.join("\n") + "\n";
    let path = Path::new(FIXTURE);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).expect("create dir");
    }
    std::fs::write(path, text).expect("write fixture");
    println!("wrote {FIXTURE} ({} cases)", all.len());
}
