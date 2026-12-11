//! Evaluation splits: 80 labelled samples, 40 development / 20 frozen /
//! 20 transfer (PR22, D33, D70).
//!
//! Each sample is one template plus one variant: a clean template is a
//! positive, and each synthetic perturbation is a negative with an exact
//! expected diagnosis. The four synthetic kinds cover register, contour,
//! timing and the checked coda; the real-voice splice is added in G6
//! (D70) and is deliberately absent here.
//!
//! Splits are drawn by template, never by measured result: a template
//! lands entirely in one split, so the frozen split cannot leak into
//! tuning and a frozen sample cannot be tuned after the fact (HC-13).
//!
//! The engine does not parse YAML (HC-10). The splits arrive as TSV:

use crate::measurement::perturbation::build_set;
use crate::scoring::diagnose::DiagnosisCode;
use crate::scoring::perturbation::{score_set, PerturbationReport, ScoreThresholds};

/// Which split a sample belongs to.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Split {
    /// 40 samples: thresholds and diagnosis may be tuned on these.
    Development,
    /// 20 samples: never used for tuning (HC-13).
    Frozen,
    /// 20 samples: transfer checks only, after development.
    Transfer,
}

impl Split {
    /// Every split, in order.
    pub const ALL: [Self; 3] = [Self::Development, Self::Frozen, Self::Transfer];

    /// Required number of samples (D33).
    #[must_use]
    pub fn expected(self) -> usize {
        match self {
            Self::Development => 40,
            Self::Frozen | Self::Transfer => 20,
        }
    }

    /// Stable name, also the TSV file stem.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Development => "development",
            Self::Frozen => "frozen",
            Self::Transfer => "transfer",
        }
    }
}

/// One evaluation sample.
#[derive(Debug, Clone, PartialEq)]
pub struct EvalSample {
    /// Template id, e.g. `YinPing-2`.
    pub template: String,
    /// Syllable count.
    pub units: usize,
    /// Variant name, e.g. `clean` or `time_stretch`.
    pub variant: String,
    /// Expected diagnosis; `None` for a clean positive.
    pub expected: Option<DiagnosisCode>,
    /// Template median curve, `2 * units` semitones.
    pub curve: Vec<f64>,
}

/// All three splits together.
#[derive(Debug, Clone, PartialEq)]
pub struct EvalSets {
    /// Development samples.
    pub development: Vec<EvalSample>,
    /// Frozen samples.
    pub frozen: Vec<EvalSample>,
    /// Transfer samples.
    pub transfer: Vec<EvalSample>,
}

/// Why a split failed to load.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EvalSetError {
    /// Wrong sample count for the split.
    WrongSize {
        /// Split name.
        split: &'static str,
        /// Samples found.
        got: usize,
        /// Samples required.
        expected: usize,
    },
    /// A line has the wrong number of columns.
    BadRow {
        /// Split name.
        split: &'static str,
        /// 1-based line number.
        line: usize,
    },
    /// A curve does not have `2 * units` points.
    BadCurve {
        /// Template id.
        template: String,
    },
    /// A variant name is not one this set supports.
    BadVariant {
        /// Template id.
        template: String,
        /// Variant found.
        variant: String,
    },
    /// The expected code is not valid for the variant.
    BadExpected {
        /// Template id.
        template: String,
        /// Variant found.
        variant: String,
    },
    /// The same template appears in more than one split.
    CrossSplit {
        /// Template id.
        template: String,
    },
}

impl std::fmt::Display for EvalSetError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::WrongSize {
                split,
                got,
                expected,
            } => write!(formatter, "{split}: {got} samples, expected {expected}"),
            Self::BadRow { split, line } => write!(formatter, "{split}:{line}: expected 5 columns"),
            Self::BadCurve { template } => write!(formatter, "{template}: bad median curve"),
            Self::BadVariant { template, variant } => {
                write!(formatter, "{template}: unknown variant {variant}")
            }
            Self::BadExpected { template, variant } => {
                write!(formatter, "{template}: {variant} with wrong expected code")
            }
            Self::CrossSplit { template } => {
                write!(formatter, "{template}: appears in more than one split")
            }
        }
    }
}

impl std::error::Error for EvalSetError {}

/// The expected diagnosis for each variant. `clean` is a positive.
#[must_use]
pub fn expected_for(variant: &str) -> Option<Option<DiagnosisCode>> {
    match variant {
        "clean" => Some(None),
        "f0_resynthesis-high" => Some(Some(DiagnosisCode::ToneRegisterWrong)),
        "f0_resynthesis-invert" => Some(Some(DiagnosisCode::ToneContourWrong)),
        "time_stretch" => Some(Some(DiagnosisCode::DurationWrong)),
        "de_check" => Some(Some(DiagnosisCode::EnteringMissing)),
        _ => None,
    }
}

fn parse_row(split: Split, line_number: usize, line: &str) -> Result<EvalSample, EvalSetError> {
    let columns: Vec<&str> = line.split('\t').collect();
    if columns.len() != 5 {
        return Err(EvalSetError::BadRow {
            split: split.name(),
            line: line_number,
        });
    }
    let template = columns[0].to_owned();
    let units: usize = columns[1].parse().map_err(|_| EvalSetError::BadRow {
        split: split.name(),
        line: line_number,
    })?;
    let variant = columns[2].to_owned();
    let expected_text = columns[3];
    let curve: Vec<f64> = columns[4]
        .split(',')
        .map(str::parse::<f64>)
        .collect::<Result<_, _>>()
        .map_err(|_| EvalSetError::BadRow {
            split: split.name(),
            line: line_number,
        })?;
    let expected = expected_for(&variant).ok_or_else(|| EvalSetError::BadVariant {
        template: template.clone(),
        variant: variant.clone(),
    })?;
    let matches = match expected {
        None => expected_text == "-",
        Some(code) => expected_text == format!("{code:?}"),
    };
    if !matches {
        return Err(EvalSetError::BadExpected { template, variant });
    }
    if curve.len() != units * 2 || !curve.iter().all(|value| value.is_finite()) {
        return Err(EvalSetError::BadCurve { template });
    }
    Ok(EvalSample {
        template,
        units,
        variant,
        expected,
        curve,
    })
}

fn parse_split(split: Split, text: &str) -> Result<Vec<EvalSample>, EvalSetError> {
    let mut samples = Vec::new();
    for (index, line) in text.lines().enumerate() {
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        samples.push(parse_row(split, index + 1, line)?);
    }
    if samples.len() != split.expected() {
        return Err(EvalSetError::WrongSize {
            split: split.name(),
            got: samples.len(),
            expected: split.expected(),
        });
    }
    Ok(samples)
}

fn templates(samples: &[EvalSample]) -> Vec<String> {
    let mut ids: Vec<String> = samples
        .iter()
        .map(|sample| sample.template.clone())
        .collect();
    ids.sort();
    ids.dedup();
    ids
}

impl EvalSets {
    /// Parse and validate all three splits.
    ///
    /// # Errors
    ///
    /// Returns [`EvalSetError`] for a wrong size, a malformed row, an
    /// unknown variant or a template shared across splits.
    pub fn build(development: &str, frozen: &str, transfer: &str) -> Result<Self, EvalSetError> {
        let sets = Self {
            development: parse_split(Split::Development, development)?,
            frozen: parse_split(Split::Frozen, frozen)?,
            transfer: parse_split(Split::Transfer, transfer)?,
        };
        let mut seen: Vec<String> = Vec::new();
        for split in Split::ALL {
            for template in templates(sets.split(split)) {
                if seen.contains(&template) {
                    return Err(EvalSetError::CrossSplit { template });
                }
                seen.push(template);
            }
        }
        Ok(sets)
    }

    /// Samples of one split.
    #[must_use]
    pub fn split(&self, split: Split) -> &[EvalSample] {
        match split {
            Split::Development => &self.development,
            Split::Frozen => &self.frozen,
            Split::Transfer => &self.transfer,
        }
    }

    /// Score every template in a split and aggregate the verdicts.
    ///
    /// Scoring a split is the only thing that reads it. Tuning code must
    /// only ever call this with [`Split::Development`].
    #[must_use]
    pub fn score(&self, split: Split, thresholds: ScoreThresholds) -> PerturbationReport {
        let mut report = PerturbationReport {
            samples: Vec::new(),
            missing: 0,
            positives: 0,
            positives_passed: 0,
        };
        let mut done: Vec<String> = Vec::new();
        for sample in self.split(split) {
            if done.contains(&sample.template) {
                continue;
            }
            done.push(sample.template.clone());
            let set = build_set(
                &sample.template,
                &sample.curve,
                sample.units,
                16_000,
                200.0,
                None,
            );
            let Ok(set) = set else {
                continue;
            };
            let partial = score_set(&set, &sample.curve, sample.units, 16_000, 200.0, thresholds);
            report.samples.extend(partial.samples);
            report.missing += partial.missing;
            report.positives += partial.positives;
            report.positives_passed += partial.positives_passed;
        }
        report
    }
}
