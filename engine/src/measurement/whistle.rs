//! Tone whistle synthesis (PR6).
//!
//! A tone whistle is a neutral vowel /a/ carrier with a target F0 contour.
//! It is **not** TTS: there is one fixed formant set for the whole signal,
//! so the spectral envelope never moves (no formant transitions, no
//! segments). The source is a harmonic series whose fundamental follows
//! the template curve; an amplitude envelope shapes each unit.
//!
//! Requirements covered:
//!
//! * neutral /a/ carrier, no language segments;
//! * works for every template curve (25 in 0.0.1);
//! * fixed formants, so the spectrum does not move;
//! * a spoken-style intro line is delivered separately as text (the
//!   caller shows it), never synthesised as speech.

use std::f64::consts::TAU;

/// Phase-in of the amplitude envelope, in seconds.
pub const ATTACK_SECONDS: f64 = 0.02;
/// Phase-out of the amplitude envelope, in seconds.
pub const RELEASE_SECONDS: f64 = 0.05;
/// Neutral vowel formants in Hz (F1, F2, F3 for /a/).
pub const FORMANT_HZ: [f64; 3] = [730.0, 1090.0, 2440.0];
/// Relative amplitude per formant band.
pub const FORMANT_GAIN: [f64; 3] = [1.0, 0.5, 0.2];
/// Bandwidth per formant in Hz.
pub const FORMANT_BANDWIDTH_HZ: [f64; 3] = [90.0, 110.0, 170.0];
/// Highest harmonic rendered, to keep the demo signal light.
pub const MAX_HARMONIC_HZ: f64 = 5_000.0;
/// The line the UI must show before playing a whistle (PR6).
pub const INTRO_LINE: &str = "这是合成调型示例，不是真人发音；只演示声调走向，不含字的读音。";

/// A whistle buffer ready for playback.
#[derive(Debug, Clone, PartialEq)]
pub struct Whistle {
    /// Mono PCM samples in `[-1, 1]`.
    pub samples: Vec<f32>,
    /// Sample rate in Hz.
    pub sample_rate: u32,
    /// Duration in seconds.
    pub seconds: f64,
}

/// Errors that stop synthesis.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WhistleError {
    /// The template has no points.
    EmptyCurve,
    /// The unit count does not match the curve.
    CurveLength { units: usize, points: usize },
    /// The unit count is zero.
    ZeroUnits,
    /// A sample rate outside the supported range.
    UnsupportedSampleRate(u32),
}

/// Convert relative semitones to Hz around a reference pitch.
#[must_use]
pub fn semitones_to_hz(semitones: f64, reference_hz: f64) -> f64 {
    reference_hz * 2f64.powf(semitones / 12.0)
}

/// The unit duration used for a whistle, in seconds.
///
/// One unit is roughly a syllable: 0.42 s for a citation tone, and the
/// same for every unit in a multi-unit template. Fixed so the same
/// template always yields the same duration.
#[must_use]
pub fn unit_seconds(_units: usize) -> f64 {
    0.42
}

/// Render one template curve as a whistle.
///
/// `curve` is the template's `median` field: `2 * units` relative
/// semitone points. The contour is interpolated linearly between the
/// points, one syllable per `unit` of the curve (two points per unit).
///
/// # Errors
///
/// Returns [`WhistleError`] for empty or mismatched curves and for
/// unsupported sample rates.
pub fn render(
    curve: &[f64],
    units: usize,
    sample_rate: u32,
    reference_hz: f64,
) -> Result<Whistle, WhistleError> {
    if curve.is_empty() {
        return Err(WhistleError::EmptyCurve);
    }
    if units == 0 {
        return Err(WhistleError::ZeroUnits);
    }
    if curve.len() != units * 2 {
        return Err(WhistleError::CurveLength {
            units,
            points: curve.len(),
        });
    }
    if !(8_000..=96_000).contains(&sample_rate) {
        return Err(WhistleError::UnsupportedSampleRate(sample_rate));
    }
    if !reference_hz.is_finite() || reference_hz <= 0.0 {
        return Err(WhistleError::EmptyCurve);
    }
    let seconds = unit_seconds(units) * units as f64;
    let total = (seconds * f64::from(sample_rate)) as usize;
    let mut samples = vec![0.0f32; total];
    let rate = f64::from(sample_rate);
    let mut phases = vec![0.0f64; harmonic_count(reference_hz)];
    for (index, sample) in samples.iter_mut().enumerate() {
        let time = index as f64 / rate;
        let progress = if total <= 1 {
            0.0
        } else {
            index as f64 / (total - 1) as f64
        };
        let position = progress * (curve.len() - 1) as f64;
        let lower = position.floor() as usize;
        let upper = (lower + 1).min(curve.len() - 1);
        let fraction = position - lower as f64;
        let semitones = curve[lower] * (1.0 - fraction) + curve[upper] * fraction;
        let f0 = semitones_to_hz(semitones, reference_hz);
        let envelope = amplitude(time, seconds);
        let mut value = 0.0f64;
        for (harmonic, phase) in phases.iter_mut().enumerate() {
            let number = (harmonic + 1) as f64;
            let frequency = f0 * number;
            if frequency > MAX_HARMONIC_HZ {
                continue;
            }
            *phase += TAU * frequency / rate;
            if *phase > TAU {
                *phase -= TAU;
            }
            value += formant_gain(frequency) * phase.sin() / number;
        }
        *sample = (value * envelope * 0.30) as f32;
    }
    Ok(Whistle {
        samples,
        sample_rate,
        seconds,
    })
}

fn harmonic_count(reference_hz: f64) -> usize {
    ((MAX_HARMONIC_HZ / reference_hz).ceil() as usize).clamp(1, 400)
}

/// Fixed spectral envelope: sum of three resonances. It depends only on
/// frequency, never on time, which is what keeps the whistle "not TTS".
fn formant_gain(frequency: f64) -> f64 {
    let mut gain = 0.0f64;
    for (index, centre) in FORMANT_HZ.iter().enumerate() {
        let distance = (frequency - centre) / FORMANT_BANDWIDTH_HZ[index];
        gain += FORMANT_GAIN[index] / (1.0 + distance * distance);
    }
    gain
}

fn amplitude(time: f64, total: f64) -> f64 {
    let attack = (time / ATTACK_SECONDS).clamp(0.0, 1.0);
    let release = ((total - time) / RELEASE_SECONDS).clamp(0.0, 1.0);
    attack.min(release)
}
