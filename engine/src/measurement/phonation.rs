//! Phonation classification (PR7).
//!
//! Voiced vs voiceless is decided before any tone judgement, and the
//! tone judge takes the phonation as `conditioned_on`.
//!
//! Output is three-valued: `Voiceless`, `BreathyVoiced` or `Undecidable`.
//! Low confidence must return `Undecidable` instead of forcing a
//! binary answer; `VoicingWrong` is then reported as low confidence and
//! does not block the other dimensions.
//!
//! Features are deliberately simple and classical (no neural runtime,
//! HC-6):
//!
//! * **HNR proxy** — the normalised autocorrelation peak of the frame.
//!   High = periodic (voiced), low = aperiodic (voiceless).
//! * **H1–H2 proxy** — energy below 1 kHz against energy between 1 and
//!   3 kHz. A breathy voice has a relatively strong first harmonic.
//! * **Zero-crossing rate** — high for fricatives and aspiration.
//!
//! The classifier is calibrated so that clean synthetic vowels land in
//! the voiced classes and synthetic noise lands in `Voiceless`.

/// A sample rate the classifier cannot use.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UnsupportedSampleRate(pub u32);

/// The three-valued phonation result.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Phonation {
    /// Periodic glottal source (modal voice).
    Voiced,
    /// Periodic source with strong low-frequency breathiness.
    BreathyVoiced,
    /// Aperiodic or strongly aspirated.
    Voiceless,
    /// Not enough evidence to choose.
    Undecidable,
}

/// Measured features for one frame.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PhonationFeatures {
    /// Normalised autocorrelation peak, `0..=1`.
    pub periodicity: f64,
    /// Low-band to mid-band energy ratio.
    pub low_ratio: f64,
    /// Zero crossings per second.
    pub zcr: f64,
}

/// One classification with its confidence.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PhonationResult {
    /// The best label.
    pub phonation: Phonation,
    /// Confidence in `0..=1`; below [`CONFIDENCE_FLOOR`] the label is
    /// [`Phonation::Undecidable`].
    pub confidence: f64,
    /// The features the decision used.
    pub features: PhonationFeatures,
}

/// Below this confidence the answer is `Undecidable`.
pub const CONFIDENCE_FLOOR: f64 = 0.55;
/// Periodicity at or above this is clearly voiced.
pub const VOICED_PERIODICITY: f64 = 0.45;
/// ZCR above this is clearly voiceless.
pub const VOICELESS_ZCR: f64 = 2_500.0;
/// Low-band ratio at or above this marks breathy voice. A modal vowel
/// carries a healthy second harmonic, so its low/mid ratio is modest.
pub const BREATHY_LOW_RATIO: f64 = 40.0;
/// Analysis window in milliseconds.
pub const WINDOW_MS: f64 = 40.0;

/// Classify one window of mono PCM.
///
/// # Errors
///
/// Returns [`UnsupportedSampleRate`] for rates outside 8–96 kHz and
/// treats an empty or too-short window as `Undecidable` with zero
/// confidence.
pub fn classify(
    window: &[f32],
    sample_rate: u32,
) -> Result<PhonationResult, UnsupportedSampleRate> {
    if !(8_000..=96_000).contains(&sample_rate) {
        return Err(UnsupportedSampleRate(sample_rate));
    }
    let features = features(window, sample_rate);
    if energy(window) <= 1e-9 {
        return Ok(PhonationResult {
            phonation: Phonation::Undecidable,
            confidence: 0.0,
            features,
        });
    }
    Ok(decide(features))
}

/// Extract the features without classifying.
#[must_use]
pub fn features(window: &[f32], sample_rate: u32) -> PhonationFeatures {
    let rate = f64::from(sample_rate);
    let periodicity = autocorrelation_peak(window);
    let (low, mid) = band_energy(window, rate);
    let low_ratio = if mid <= f64::EPSILON { 0.0 } else { low / mid };
    let zcr = zero_crossing_rate(window, rate);
    PhonationFeatures {
        periodicity,
        low_ratio,
        zcr,
    }
}

/// Apply the decision rules to measured features.
#[must_use]
pub fn decide(features: PhonationFeatures) -> PhonationResult {
    let (label, confidence) = if features.periodicity >= VOICED_PERIODICITY {
        if features.low_ratio >= BREATHY_LOW_RATIO {
            (Phonation::BreathyVoiced, 0.6 + 0.4 * features.periodicity)
        } else {
            (Phonation::Voiced, 0.6 + 0.4 * features.periodicity)
        }
    } else if features.zcr >= VOICELESS_ZCR || features.periodicity < 0.2 {
        (
            Phonation::Voiceless,
            0.6 + 0.4 * (1.0 - features.periodicity),
        )
    } else {
        (Phonation::Undecidable, 0.4)
    };
    if confidence < CONFIDENCE_FLOOR {
        PhonationResult {
            phonation: Phonation::Undecidable,
            confidence,
            features,
        }
    } else {
        PhonationResult {
            phonation: label,
            confidence,
            features,
        }
    }
}

fn energy(window: &[f32]) -> f64 {
    window
        .iter()
        .map(|sample| f64::from(*sample) * f64::from(*sample))
        .sum()
}

fn autocorrelation_peak(window: &[f32]) -> f64 {
    if window.len() < 4 {
        return 0.0;
    }
    let mut energy = 0.0f64;
    for sample in window {
        energy += f64::from(*sample) * f64::from(*sample);
    }
    if energy <= f64::EPSILON {
        return 0.0;
    }
    let min_lag = (window.len() / 200).max(2);
    let max_lag = window.len() / 2;
    let mut best = 0.0f64;
    for lag in min_lag..max_lag {
        let mut sum = 0.0f64;
        for index in 0..(window.len() - lag) {
            sum += f64::from(window[index]) * f64::from(window[index + lag]);
        }
        let normalised = sum / energy;
        if normalised > best {
            best = normalised;
        }
    }
    best.clamp(0.0, 1.0)
}

fn band_energy(window: &[f32], rate: f64) -> (f64, f64) {
    // Mean removal first: the DC offset of a finite window leaks into any
    // low-pass and would swamp the ratio.
    if window.is_empty() {
        return (0.0, 0.0);
    }
    let mean = window.iter().map(|value| f64::from(*value)).sum::<f64>() / window.len() as f64;
    let alpha = (-2.0 * std::f64::consts::PI * 900.0 / rate).exp();
    let mut low_state = 0.0f64;
    let mut low_energy = 0.0f64;
    let mut mid_energy = 0.0f64;
    for sample in window {
        let value = f64::from(*sample) - mean;
        low_state = alpha * low_state + (1.0 - alpha) * value;
        low_energy += low_state * low_state;
        mid_energy += (value - low_state) * (value - low_state);
    }
    (low_energy, mid_energy)
}

fn zero_crossing_rate(window: &[f32], rate: f64) -> f64 {
    if window.len() < 2 {
        return 0.0;
    }
    let crossings = window
        .windows(2)
        .filter(|pair| (pair[0] >= 0.0) != (pair[1] >= 0.0))
        .count();
    let seconds = window.len() as f64 / rate;
    crossings as f64 / seconds
}
