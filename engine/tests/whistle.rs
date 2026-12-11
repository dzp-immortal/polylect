//! Tone whistle tests (PR6).
//!
//! Every template curve must render; the spectral envelope must stay
//! fixed (so it is not TTS); and the intro line must exist.

use engine::measurement::f0::estimate;
use engine::measurement::whistle::{
    render, semitones_to_hz, unit_seconds, WhistleError, INTRO_LINE, MAX_HARMONIC_HZ,
};

const RATE: u32 = 48_000;
const REFERENCE_HZ: f64 = 150.0;
const FIXTURE: &str = include_str!("fixtures/tone_templates.tsv");

struct Template {
    id: String,
    units: usize,
    median: Vec<f64>,
}

fn templates() -> Vec<Template> {
    FIXTURE
        .lines()
        .filter(|line| !line.trim().is_empty())
        .map(|line| {
            let mut parts = line.split('\t');
            let id = parts.next().expect("id").to_string();
            let units: usize = parts.next().expect("units").parse().expect("units");
            let median: Vec<f64> = parts
                .next()
                .expect("median")
                .split(',')
                .map(|value| value.parse().expect("number"))
                .collect();
            Template { id, units, median }
        })
        .collect()
}

fn whistle_peak_db(samples: &[f32]) -> Vec<f64> {
    // Crude magnitude spectrum via a DFT at a coarse grid; enough to show
    // the envelope does not move between windows.
    let window = 2048;
    let hop = 1024;
    let mut frames = Vec::new();
    let mut start = 0;
    while start + window <= samples.len() {
        let slice = &samples[start..start + window];
        let mut spectrum = vec![0.0f64; 64];
        for (bin, value) in spectrum.iter_mut().enumerate() {
            let frequency = 100.0 + bin as f64 * 70.0;
            let mut real = 0.0;
            let mut imag = 0.0;
            for (index, sample) in slice.iter().enumerate() {
                let phase = std::f64::consts::TAU * frequency * index as f64 / f64::from(RATE);
                real += f64::from(*sample) * phase.cos();
                imag += f64::from(*sample) * phase.sin();
            }
            *value = (real * real + imag * imag).sqrt();
        }
        let peak = spectrum.iter().copied().fold(0.0f64, f64::max);
        frames.push(20.0 * (peak + 1e-12).log10());
        start += hop;
    }
    frames
}

#[test]
fn measurement_whistle_renders_every_template() {
    for template in templates() {
        let whistle = render(&template.median, template.units, RATE, REFERENCE_HZ)
            .unwrap_or_else(|error| panic!("{}: {error:?}", template.id));
        assert!(!whistle.samples.is_empty(), "{}", template.id);
        assert!(
            (whistle.seconds - unit_seconds(template.units) * template.units as f64).abs() < 1e-9,
            "{}",
            template.id
        );
        let peak = whistle
            .samples
            .iter()
            .map(|sample| sample.abs())
            .fold(0.0f32, f32::max);
        assert!(peak <= 1.0, "{} clips at {peak}", template.id);
        assert!(peak > 0.05, "{} is silent", template.id);
    }
}

#[test]
fn measurement_whistle_has_25_templates() {
    assert_eq!(templates().len(), 25);
}

#[test]
fn measurement_whistle_tracks_the_target_contour() {
    // A falling contour must be measurably lower at the end than the start.
    let falling = [6.0, -6.0];
    let whistle = render(&falling, 1, RATE, REFERENCE_HZ).unwrap();
    let track = estimate(&whistle.samples, RATE).unwrap().expect("voiced");
    let values: Vec<f64> = track.semitones().into_iter().flatten().collect();
    let head = values[..values.len() / 4].iter().sum::<f64>() / (values.len() / 4) as f64;
    let tail = values[values.len() * 3 / 4..].iter().sum::<f64>()
        / (values.len() - values.len() * 3 / 4) as f64;
    assert!(head > tail + 4.0, "head {head}, tail {tail}");
}

#[test]
fn measurement_whistle_envelope_does_not_move() {
    // The spectral envelope is fixed by construction; the peak level per
    // frame must stay within a narrow band after the attack.
    let curve = [6.0, 6.0];
    let whistle = render(&curve, 1, RATE, REFERENCE_HZ).unwrap();
    let levels = whistle_peak_db(&whistle.samples);
    let steady: Vec<f64> = levels
        .iter()
        .copied()
        .skip(levels.len() / 4)
        .take(levels.len() / 2)
        .collect();
    let min = steady.iter().copied().fold(f64::INFINITY, f64::min);
    let max = steady.iter().copied().fold(f64::NEG_INFINITY, f64::max);
    assert!(max - min < 3.0, "envelope moved by {:.1} dB", max - min);
}

#[test]
fn measurement_whistle_has_no_audio_segments() {
    // One flat envelope and fixed formants: the signal is a harmonic
    // stack, so its zero-crossing rate stays near 2*f0.
    let whistle = render(&[0.0, 0.0], 1, RATE, REFERENCE_HZ).unwrap();
    let steady = &whistle.samples[whistle.samples.len() / 4..whistle.samples.len() / 2];
    let crossings = steady
        .windows(2)
        .filter(|pair| (pair[0] >= 0.0) != (pair[1] >= 0.0))
        .count();
    let seconds = steady.len() as f64 / f64::from(RATE);
    let rate = crossings as f64 / seconds;
    let f0 = semitones_to_hz(0.0, REFERENCE_HZ);
    let harmonic = rate / f0;
    assert!(
        (harmonic - harmonic.round()).abs() < 0.25,
        "zero-crossing rate {rate:.1} Hz is not a multiple of F0 {f0}"
    );
}

#[test]
fn measurement_whistle_rejects_bad_input() {
    assert_eq!(
        render(&[], 1, RATE, REFERENCE_HZ),
        Err(WhistleError::EmptyCurve)
    );
    assert_eq!(
        render(&[0.0, 0.0], 0, RATE, REFERENCE_HZ),
        Err(WhistleError::ZeroUnits)
    );
    assert_eq!(
        render(&[0.0, 0.0, 0.0], 1, RATE, REFERENCE_HZ),
        Err(WhistleError::CurveLength {
            units: 1,
            points: 3
        })
    );
    assert_eq!(
        render(&[0.0, 0.0], 1, 1_000, REFERENCE_HZ),
        Err(WhistleError::UnsupportedSampleRate(1_000))
    );
}

#[test]
fn measurement_whistle_has_an_intro_line() {
    assert!(INTRO_LINE.contains("不是真人发音"));
    assert!(INTRO_LINE.contains("声调"));
}

#[test]
fn measurement_whistle_harmonics_are_bounded() {
    let ceiling = std::hint::black_box(MAX_HARMONIC_HZ);
    assert!(ceiling <= 8_000.0);
    assert!((semitones_to_hz(12.0, 100.0) - 200.0).abs() < 1e-9);
}
