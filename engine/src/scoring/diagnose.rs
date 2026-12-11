//! Diagnosis: codes, priority and short-board aggregation (PR10, HC-1).
//!
//! A diagnosis carries `primary / secondary / position / expected /
//! observed / evaluated / not_evaluated`. The primary follows the
//! priority table in `23-diagnosis-remediation.md`; the aggregation
//! never averages dimensions, and a dimension that cannot be judged
//! refuses the whole item.

use std::fmt;

/// The seven diagnosis codes of 0.0.1. Exactly seven (HC-1).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum DiagnosisCode {
    /// Tone contour direction or shape is wrong.
    ToneContourWrong,
    /// Whole-register shift.
    ToneRegisterWrong,
    /// Timing distribution inside or between syllables.
    ToneTimingWrong,
    /// Missing glottal stop / checked coda.
    EnteringMissing,
    /// Duration ratio outside tolerance.
    DurationWrong,
    /// Voicing / VOT error.
    VoicingWrong,
    /// Signal not evaluable.
    NotEvaluable,
}

impl DiagnosisCode {
    /// Every code, exactly seven.
    pub const ALL: [Self; 7] = [
        Self::ToneContourWrong,
        Self::ToneRegisterWrong,
        Self::ToneTimingWrong,
        Self::EnteringMissing,
        Self::DurationWrong,
        Self::VoicingWrong,
        Self::NotEvaluable,
    ];

    /// The decision-table priority; lower wins.
    ///
    /// Refusal first, then the concrete segmental errors, then the
    /// prosodic ones (see `23-diagnosis-remediation.md` section 3).
    #[must_use]
    pub fn priority(self) -> u8 {
        match self {
            Self::NotEvaluable => 0,
            Self::EnteringMissing => 1,
            Self::DurationWrong => 2,
            Self::VoicingWrong => 3,
            Self::ToneRegisterWrong => 4,
            Self::ToneContourWrong => 5,
            Self::ToneTimingWrong => 6,
        }
    }
}

impl fmt::Display for DiagnosisCode {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        let name = match self {
            Self::ToneContourWrong => "ToneContourWrong",
            Self::ToneRegisterWrong => "ToneRegisterWrong",
            Self::ToneTimingWrong => "ToneTimingWrong",
            Self::EnteringMissing => "EnteringMissing",
            Self::DurationWrong => "DurationWrong",
            Self::VoicingWrong => "VoicingWrong",
            Self::NotEvaluable => "NotEvaluable",
        };
        formatter.write_str(name)
    }
}

/// A dimension's result for short-board aggregation.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Dimension {
    /// Human name, e.g. `"contour"`.
    pub name: &'static str,
    /// Score in `0..=1`, or `None` when this dimension cannot be judged.
    pub score: Option<f64>,
    /// The diagnosis this dimension would raise when it is the weakest.
    pub diagnosis: DiagnosisCode,
}

/// The aggregated result.
#[derive(Debug, Clone, PartialEq)]
pub struct Aggregate {
    /// The code the UI reports as primary.
    pub primary: DiagnosisCode,
    /// The other triggered codes, sorted by priority.
    pub secondary: Vec<DiagnosisCode>,
    /// Whether anything at all could be judged.
    pub evaluated: bool,
    /// Dimensions that could not be judged.
    pub not_evaluated: Vec<&'static str>,
    /// The dimension that produced the primary code, if any.
    pub weakest: Option<&'static str>,
}

/// Short-board aggregation (PR10).
///
/// No averaging: the lowest score wins. If any dimension cannot be
/// evaluated the whole item is refused as `NotEvaluable`. Triggered
/// codes are ordered by the priority table, not by score.
#[must_use]
pub fn aggregate(dimensions: &[Dimension]) -> Aggregate {
    let not_evaluated: Vec<&'static str> = dimensions
        .iter()
        .filter(|dimension| dimension.score.is_none())
        .map(|dimension| dimension.name)
        .collect();
    if !not_evaluated.is_empty() {
        return Aggregate {
            primary: DiagnosisCode::NotEvaluable,
            secondary: Vec::new(),
            evaluated: false,
            not_evaluated,
            weakest: None,
        };
    }
    let mut triggered: Vec<(f64, &'static str, DiagnosisCode)> = dimensions
        .iter()
        .filter_map(|dimension| {
            dimension
                .score
                .filter(|score| *score < 1.0)
                .map(|score| (score, dimension.name, dimension.diagnosis))
        })
        .collect();
    triggered.sort_by(|left, right| {
        left.0
            .total_cmp(&right.0)
            .then(left.2.priority().cmp(&right.2.priority()))
            .then(left.1.cmp(right.1))
    });
    let Some((_, weakest, primary)) = triggered.first().copied() else {
        return Aggregate {
            primary: DiagnosisCode::ToneContourWrong,
            secondary: Vec::new(),
            evaluated: true,
            not_evaluated: Vec::new(),
            weakest: None,
        };
    };
    let mut secondary: Vec<DiagnosisCode> =
        triggered.iter().skip(1).map(|(_, _, code)| *code).collect();
    secondary.sort_by_key(|code| code.priority());
    secondary.dedup();
    Aggregate {
        primary,
        secondary,
        evaluated: true,
        not_evaluated: Vec::new(),
        weakest: Some(weakest),
    }
}

/// Pick the primary code from candidates using the priority table.
#[must_use]
pub fn pick_primary(candidates: &[DiagnosisCode]) -> Option<DiagnosisCode> {
    candidates
        .iter()
        .copied()
        .min_by_key(|code| code.priority())
}
