//! Duration model (PR14, D20).
//!
//! A tone's pitch contour says nothing about how long the syllable lasts.
//! The duration model supplies that: eight `Tone8` keys, checked tones at
//! 50% of a loose syllable (inside the 0.40–0.60 band), and
//! `DurationWrong` uses the model rather than a hard-coded factor.
//!
//! The runtime values come from `inventory.yaml`; the engine does not
//! know the language. A caller passes the map in, and the model checks
//! the invariants that must hold for any language: all eight tones
//! present, checked tones inside the band and loose tones at 1.0.

use std::collections::BTreeMap;

/// Seven-ish tone labels are language data; the engine only needs the
/// names to stay opaque while checking that the count is eight.
pub const TONE_COUNT: usize = 8;
/// Lower bound of the checked/loose duration ratio (D20).
pub const ENTERING_MIN_RATIO: f64 = 0.40;
/// Upper bound of the checked/loose duration ratio (D20).
pub const ENTERING_MAX_RATIO: f64 = 0.60;
/// The loose-syllable reference duration.
pub const LOOSE_DURATION: f64 = 1.0;
/// Duration tolerance as a factor of the expected value (PR9/MC-11).
pub const DURATION_TOLERANCE: f64 = 2.5;
/// The share of the loose duration that still reads as checked.
pub const ENTERING_TARGET: f64 = 0.50;

/// Errors from building or using the model.
#[derive(Debug, Clone, PartialEq)]
pub enum DurationError {
    /// A tone is missing from the map.
    MissingTone(String),
    /// The map has an unexpected entry.
    UnknownTone(String),
    /// A duration is not positive and finite.
    BadDuration(String),
    /// A checked tone sits outside 0.40–0.60.
    EnteringOutOfBand { tone: String, value: f64 },
    /// A loose tone is not 1.0.
    LooseNotReference { tone: String, value: f64 },
    /// The caller asked about a tone the model does not know.
    MissingKey(String),
}

/// Which tones are checked (entering) and which are loose.
#[derive(Debug, Clone, PartialEq)]
pub struct ToneClass {
    /// Label of the checked tones.
    pub checked: Vec<String>,
    /// Label of the loose tones.
    pub loose: Vec<String>,
}

/// A validated duration model.
#[derive(Debug, Clone, PartialEq)]
pub struct DurationModel {
    per_tone: BTreeMap<String, f64>,
    checked: Vec<String>,
}

impl DurationModel {
    /// Build the model from the eight tone durations and the checked set.
    ///
    /// # Errors
    ///
    /// Returns [`DurationError`] when a tone is missing or unknown, a
    /// value is non-positive, a checked tone is outside the band, or a
    /// loose tone is not exactly 1.0.
    pub fn new(
        per_tone: &BTreeMap<String, f64>,
        checked: &[String],
    ) -> Result<Self, DurationError> {
        if per_tone.len() != TONE_COUNT {
            let missing = per_tone
                .keys()
                .next()
                .map_or_else(String::new, Clone::clone);
            return Err(DurationError::MissingTone(missing));
        }
        for (tone, value) in per_tone {
            if !value.is_finite() || *value <= 0.0 {
                return Err(DurationError::BadDuration(tone.clone()));
            }
            if checked.contains(tone) {
                if !(ENTERING_MIN_RATIO..=ENTERING_MAX_RATIO).contains(value) {
                    return Err(DurationError::EnteringOutOfBand {
                        tone: tone.clone(),
                        value: *value,
                    });
                }
            } else if (value - LOOSE_DURATION).abs() > f64::EPSILON {
                return Err(DurationError::LooseNotReference {
                    tone: tone.clone(),
                    value: *value,
                });
            }
        }
        for tone in checked {
            if !per_tone.contains_key(tone) {
                return Err(DurationError::UnknownTone(tone.clone()));
            }
        }
        Ok(Self {
            per_tone: per_tone.clone(),
            checked: checked.to_vec(),
        })
    }

    /// The expected duration for a tone, in loose-syllable units.
    ///
    /// # Errors
    ///
    /// Returns [`DurationError::MissingKey`] for an unknown tone.
    pub fn expected(&self, tone: &str) -> Result<f64, DurationError> {
        self.per_tone
            .get(tone)
            .copied()
            .ok_or_else(|| DurationError::MissingKey(tone.to_owned()))
    }

    /// All eight durations.
    #[must_use]
    pub fn per_tone(&self) -> &BTreeMap<String, f64> {
        &self.per_tone
    }

    /// The checked tones, sorted.
    #[must_use]
    pub fn checked(&self) -> &[String] {
        &self.checked
    }

    /// Whether a tone is checked.
    #[must_use]
    pub fn is_checked(&self, tone: &str) -> bool {
        self.checked.iter().any(|entry| entry == tone)
    }

    /// Classify an observed duration against the model.
    ///
    /// Returns the ratio against the expected duration. `DurationWrong`
    /// fires when the ratio leaves `[1/2.5, 2.5]`; the caller converts
    /// that to the diagnosis, so the threshold lives in one place.
    ///
    /// # Errors
    ///
    /// Returns [`DurationError::MissingKey`] for an unknown tone and
    /// [`DurationError::BadDuration`] for a non-positive observed value.
    pub fn classify(&self, tone: &str, observed: f64) -> Result<DurationVerdict, DurationError> {
        let expected = self.expected(tone)?;
        if !observed.is_finite() || observed <= 0.0 {
            return Err(DurationError::BadDuration(tone.to_owned()));
        }
        let ratio = observed / expected;
        let wrong = ratio > DURATION_TOLERANCE || ratio < 1.0 / DURATION_TOLERANCE;
        Ok(DurationVerdict {
            tone: tone.to_owned(),
            expected,
            observed,
            ratio,
            wrong,
        })
    }
}

/// The outcome of one duration classification.
#[derive(Debug, Clone, PartialEq)]
pub struct DurationVerdict {
    /// Tone that was checked.
    pub tone: String,
    /// Expected duration in loose units.
    pub expected: f64,
    /// Observed duration in loose units.
    pub observed: f64,
    /// `observed / expected`.
    pub ratio: f64,
    /// Whether the ratio leaves the tolerance band.
    pub wrong: bool,
}

impl DurationVerdict {
    /// Whether this should raise `DurationWrong`.
    #[must_use]
    pub fn is_duration_wrong(&self) -> bool {
        self.wrong
    }
}

/// Build the model from an inventory document's `duration` section.
///
/// The checked set is supplied by the caller because "which eight tones
/// are checked" is language data: the engine must not hard-code `入`.
///
/// # Errors
///
/// Returns [`DurationError`] for a malformed map or a band violation.
pub fn from_inventory(
    per_tone: &BTreeMap<String, f64>,
    checked: &[String],
) -> Result<DurationModel, DurationError> {
    DurationModel::new(per_tone, checked)
}
