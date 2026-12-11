//! Mastery: skills (four components) and lexical items (three faces) (PR14).
//!
//! Skill mastery combines four components with hypothesis weights:
//!
//! ```text
//! mastery = 0.45*fit + 0.30*consistency + 0.20*retention + 0.05*fluency
//! ```
//!
//! `fit` needs a trustworthy template: a source other than literature,
//! at least three speakers and no unresolved alternative. When it is not
//! available the weights degrade as registered in B17 instead of
//! inventing a value:
//!
//! | available | weights |
//! |---|---|
//! | fit + consistency + retention | 0.45/0.30/0.20 + 0.05 fluency |
//! | fit + consistency (no cross-day data) | 0.55/0.40 + 0.05 fluency |
//! | fit only | 1.0 fit |
//! | no fit (template doubtful) | 0.60 consistency + 0.40 retention |
//! | nothing | 0 |
//!
//! Graduation is a short-board condition: fluency can never compensate
//! a failing fit, consistency or retention. Lexical mastery keeps three
//! independent faces (`form_meaning`, `meaning_form`, `production`), and
//! the item queue is separate from the skill queue.

use std::collections::BTreeMap;

/// Mastery weight for `fit` (B17 hypothesis).
pub const WEIGHT_FIT: f64 = 0.45;
/// Mastery weight for `consistency`.
pub const WEIGHT_CONSISTENCY: f64 = 0.30;
/// Mastery weight for `retention`.
pub const WEIGHT_RETENTION: f64 = 0.20;
/// Mastery weight for `fluency`; reported separately, never compensating.
pub const WEIGHT_FLUENCY: f64 = 0.05;
/// Fallback weight for `fit` when no cross-day evidence exists.
pub const FALLBACK_FIT: f64 = 0.55;
/// Fallback weight for `consistency` when no cross-day evidence exists.
pub const FALLBACK_CONSISTENCY: f64 = 0.40;
/// Weight for `consistency` when the template is doubtful.
pub const NO_FIT_CONSISTENCY: f64 = 0.60;
/// Weight for `retention` when the template is doubtful.
pub const NO_FIT_RETENTION: f64 = 0.40;
/// Graduation short-board threshold for each of fit/consistency/retention.
pub const GRADUATION_FLOOR: f64 = 0.80;
/// Number of speakers a template needs before `fit` is trustworthy.
pub const MIN_TEMPLATE_SPEAKERS: usize = 3;
/// Weight applied to a lexical link, unchanged from P14.
pub const DEFAULT_LINK_WEIGHT: f64 = 1.0;
/// Gain per correct lexical attempt on one face.
pub const LEXICAL_GAIN: f64 = 0.50;
/// Relative drop that marks a face as regressing.
pub const LEXICAL_DECAY: f64 = 0.85;

/// Where a template's tolerance comes from.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToleranceSource {
    /// Literature values only; not a measured distribution.
    Literature,
    /// Measured from a corpus.
    WenetSpeechWu,
}

/// A template's trustworthiness for the `fit` component.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TemplateTrust {
    /// Where the tolerance comes from.
    pub source: ToleranceSource,
    /// Number of speakers behind the distribution.
    pub n_speakers: usize,
    /// Weight of unresolved alternatives in `0..=1`.
    pub unresolved: f64,
}

impl TemplateTrust {
    /// Whether the template is doubtful by the PR14 definition.
    #[must_use]
    pub fn is_doubtful(&self) -> bool {
        self.source == ToleranceSource::Literature
            || self.unresolved > 0.0
            || self.n_speakers < MIN_TEMPLATE_SPEAKERS
    }
}

/// The four skill-mastery components. `None` means "no evidence yet".
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct MasteryParts {
    /// Acoustic fit against a trustworthy template.
    pub fit: Option<f64>,
    /// Cross-attempt stability; does not need a template.
    pub consistency: Option<f64>,
    /// Cross-day retention.
    pub retention: Option<f64>,
    /// Fluency; secondary and reported separately.
    pub fluency: Option<f64>,
}

/// How the mastery number was assembled.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MasteryBasis {
    /// All four components present.
    AllFour,
    /// No cross-day evidence yet.
    NoRetention,
    /// Only fit is available.
    FitOnly,
    /// Template doubtful, so fit is excluded.
    NoFit,
    /// Nothing usable.
    Empty,
}

/// The mastery value with the weights that produced it.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Mastery {
    /// The combined value in `0..=1`.
    pub value: f64,
    /// Which degradation path was used.
    pub basis: MasteryBasis,
    /// Fluency value, reported on its own and never compensating.
    pub fluency: Option<f64>,
}

/// Compute skill mastery (PR14, B17).
#[must_use]
pub fn skill_mastery(parts: MasteryParts) -> Mastery {
    let fluency = parts.fluency.map(|value| value.clamp(0.0, 1.0));
    let fit = parts.fit.map(|value| value.clamp(0.0, 1.0));
    let consistency = parts.consistency.map(|value| value.clamp(0.0, 1.0));
    let retention = parts.retention.map(|value| value.clamp(0.0, 1.0));
    let fluency_share = fluency.unwrap_or(0.0) * WEIGHT_FLUENCY;
    let (value, basis) = match (fit, consistency, retention) {
        (Some(fit), Some(consistency), Some(retention)) => (
            WEIGHT_FIT * fit
                + WEIGHT_CONSISTENCY * consistency
                + WEIGHT_RETENTION * retention
                + fluency_share,
            MasteryBasis::AllFour,
        ),
        (Some(fit), Some(consistency), None) => (
            FALLBACK_FIT * fit + FALLBACK_CONSISTENCY * consistency + fluency_share,
            MasteryBasis::NoRetention,
        ),
        (Some(fit), None, None) => (fit, MasteryBasis::FitOnly),
        (None, Some(consistency), Some(retention)) => (
            NO_FIT_CONSISTENCY * consistency + NO_FIT_RETENTION * retention + fluency_share * 0.0,
            MasteryBasis::NoFit,
        ),
        (Some(fit), None, Some(retention)) => ((fit + retention) / 2.0, MasteryBasis::NoRetention),
        (None, Some(consistency), None) => (consistency, MasteryBasis::NoFit),
        (None, None, Some(retention)) => (retention, MasteryBasis::NoFit),
        (None, None, None) => (0.0, MasteryBasis::Empty),
    };
    Mastery {
        value: value.clamp(0.0, 1.0),
        basis,
        fluency,
    }
}

/// Whether a skill may graduate.
///
/// Graduation is a short-board condition: every required component must
/// reach [`GRADUATION_FLOOR`] on its own. Fluency is not required and
/// cannot compensate.
#[must_use]
pub fn may_graduate(parts: MasteryParts) -> bool {
    let required = [parts.fit, parts.consistency, parts.retention];
    let present: Vec<f64> = required.iter().filter_map(|value| *value).collect();
    if present.len() < 2 {
        return false;
    }
    present.iter().all(|value| *value >= GRADUATION_FLOOR)
}

/// The three independent lexical faces (LC8).
#[derive(Debug, Clone, PartialEq)]
pub struct LexicalState {
    /// Word id.
    pub word: String,
    /// Recognise form, then meaning.
    pub form_meaning: f64,
    /// Produce the form from meaning.
    pub meaning_form: f64,
    /// Say it in a task.
    pub production: f64,
    /// How many attempts have landed on each face.
    pub attempts: BTreeMap<String, u32>,
}

impl LexicalState {
    /// A new word with all three faces at zero.
    #[must_use]
    pub fn new(word: impl Into<String>) -> Self {
        Self {
            word: word.into(),
            form_meaning: 0.0,
            meaning_form: 0.0,
            production: 0.0,
            attempts: BTreeMap::new(),
        }
    }

    /// Apply one lexical attempt to exactly one face.
    ///
    /// A correct recognition never lifts production; each face is
    /// updated only by its own evidence.
    pub fn record(&mut self, face: LexicalFace, correct: bool) {
        let target = match face {
            LexicalFace::FormMeaning => &mut self.form_meaning,
            LexicalFace::MeaningForm => &mut self.meaning_form,
            LexicalFace::Production => &mut self.production,
        };
        if correct {
            *target = (*target + LEXICAL_GAIN * (1.0 - *target)).clamp(0.0, 1.0);
        } else {
            *target = (*target * LEXICAL_DECAY).clamp(0.0, 1.0);
        }
        *self.attempts.entry(face.name().to_owned()).or_insert(0) += 1;
    }

    /// The lowest face; the one the next task should target.
    #[must_use]
    pub fn weakest_face(&self) -> LexicalFace {
        let faces = [
            (LexicalFace::FormMeaning, self.form_meaning),
            (LexicalFace::MeaningForm, self.meaning_form),
            (LexicalFace::Production, self.production),
        ];
        faces
            .iter()
            .min_by(|left, right| {
                left.1
                    .total_cmp(&right.1)
                    .then(left.0.name().cmp(right.0.name()))
            })
            .map_or(LexicalFace::FormMeaning, |entry| entry.0)
    }
}

/// One lexical face.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum LexicalFace {
    /// Form to meaning (recognition).
    FormMeaning,
    /// Meaning to form (recall).
    MeaningForm,
    /// Use in production.
    Production,
}

impl LexicalFace {
    /// The stable name used in files and attempt logs.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::FormMeaning => "form_meaning",
            Self::MeaningForm => "meaning_form",
            Self::Production => "production",
        }
    }
}

/// Consistency: one minus the coefficient of variation, clamped.
///
/// `scores` are per-attempt fit values in `0..=1`. Fewer than two
/// attempts have no consistency evidence.
#[must_use]
pub fn consistency(scores: &[f64]) -> Option<f64> {
    if scores.len() < 2 {
        return None;
    }
    let count = scores.len() as f64;
    let mean = scores.iter().sum::<f64>() / count;
    if mean <= f64::EPSILON {
        return Some(0.0);
    }
    let variance = scores
        .iter()
        .map(|score| (score - mean).powi(2))
        .sum::<f64>()
        / count;
    let cv = variance.sqrt() / mean;
    Some((1.0 - cv).clamp(0.0, 1.0))
}

/// Fit: how close the observed curve is to the template.
///
/// `distance` is the normalised DTW distance; `tolerance` is the radius
/// that still counts as a match. A distance at or beyond twice the
/// tolerance is zero fit.
#[must_use]
pub fn fit(distance: f64, tolerance: f64) -> f64 {
    if tolerance <= 0.0 || !distance.is_finite() {
        return 0.0;
    }
    (1.0 - distance / (2.0 * tolerance)).clamp(0.0, 1.0)
}

/// Sensitivity band for one component weight.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SensitivityPoint {
    /// The weight shifted by the perturbation.
    pub weight: f64,
    /// Mastery recomputed with that weight, the others unchanged.
    pub mastery: f64,
}

/// Sensitivity analysis over the mastery weights (PR14 asks for one).
///
/// Returns, per weight, the mastery at `weight ± delta` while the other
/// weights stay as registered. This shows how much the assumption moves
/// the result; it does not validate the weights.
#[must_use]
pub fn sensitivity(
    parts: MasteryParts,
    delta: f64,
) -> BTreeMap<&'static str, Vec<SensitivityPoint>> {
    let fit = parts.fit.unwrap_or(0.0).clamp(0.0, 1.0);
    let consistency_value = parts.consistency.unwrap_or(0.0).clamp(0.0, 1.0);
    let retention = parts.retention.unwrap_or(0.0).clamp(0.0, 1.0);
    let fluency = parts.fluency.unwrap_or(0.0).clamp(0.0, 1.0);
    let mut values = BTreeMap::new();
    for (name, base) in [
        ("fit", WEIGHT_FIT),
        ("consistency", WEIGHT_CONSISTENCY),
        ("retention", WEIGHT_RETENTION),
        ("fluency", WEIGHT_FLUENCY),
    ] {
        let others = [
            (fit, WEIGHT_FIT),
            (consistency_value, WEIGHT_CONSISTENCY),
            (retention, WEIGHT_RETENTION),
            (fluency, WEIGHT_FLUENCY),
        ];
        let component = match name {
            "fit" => fit,
            "consistency" => consistency_value,
            "retention" => retention,
            _ => fluency,
        };
        let rest: f64 = others
            .iter()
            .filter(|(_, weight)| (*weight - base).abs() > f64::EPSILON)
            .map(|(value, weight)| value * weight)
            .sum();
        let low = (rest + (base - delta).max(0.0) * component).clamp(0.0, 1.0);
        let high = (rest + (base + delta) * component).clamp(0.0, 1.0);
        values.insert(
            name,
            vec![
                SensitivityPoint {
                    weight: (base - delta).max(0.0),
                    mastery: low,
                },
                SensitivityPoint {
                    weight: base + delta,
                    mastery: high,
                },
            ],
        );
    }
    values
}
