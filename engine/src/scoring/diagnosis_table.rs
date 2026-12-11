//! Diagnosis decision table (PR11, 23-diagnosis-remediation sections 3–4).
//!
//! Priority order, first hit wins:
//!
//! 0. refusal gate -> `NotEvaluable`, nothing else;
//! 1. entering skill with a missing glottal stop and ratio below 0.70 ->
//!    `EnteringMissing`;
//! 2. duration ratio outside its band -> `DurationWrong`;
//! 3. confident voicing error -> `VoicingWrong`;
//! 4. register outside tolerance while the shape is inside ->
//!    `ToneRegisterWrong`;
//! 5. shape distance over threshold while register is inside ->
//!    `ToneContourWrong`;
//! 6. timing distance over threshold -> `ToneTimingWrong`.
//!
//! Overlaps go to `secondary`; the primary is never an average.

use crate::scoring::diagnose::DiagnosisCode;

/// A skill's kind, as far as the decision table is concerned.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SkillKind {
    /// A checked (entering) syllable.
    Entering,
    /// Any other syllable.
    Loose,
}

/// The evidence the table reads. `None` means "not measured".
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Evidence {
    /// Signal refused by the four-threshold gate.
    pub refused: bool,
    /// Whether the coda closed.
    pub checked_coda: Option<bool>,
    /// Duration ratio against the expected duration.
    pub duration_ratio: Option<f64>,
    /// Whether the voicing measurement is confident.
    pub voicing_confident: bool,
    /// Whether voicing matched.
    pub voicing_ok: Option<bool>,
    /// Register offset in semitones.
    pub register_shift: Option<f64>,
    /// Whether the contour shape is inside tolerance.
    pub shape_ok: Option<bool>,
    /// Timing distance.
    pub timing_distance: Option<f64>,
}

/// Thresholds for the table.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Thresholds {
    /// Entering duration band, low.
    pub entering_low: f64,
    /// Entering duration band, high.
    pub entering_high: f64,
    /// Loose duration ratio ceiling.
    pub loose_max_ratio: f64,
    /// Register tolerance in semitones.
    pub register_tolerance: f64,
    /// Timing distance limit.
    pub timing_limit: f64,
}

impl Default for Thresholds {
    fn default() -> Self {
        Self {
            entering_low: 0.40,
            entering_high: 0.60,
            loose_max_ratio: 2.5,
            register_tolerance: 2.5,
            timing_limit: 0.35,
        }
    }
}

/// The full decision.
#[derive(Debug, Clone, PartialEq)]
pub struct Decision {
    /// One primary code.
    pub primary: DiagnosisCode,
    /// Other triggered codes, priority-ordered.
    pub secondary: Vec<DiagnosisCode>,
}

impl Decision {
    /// Whether anything was flagged.
    #[must_use]
    pub fn is_clean(&self) -> bool {
        self.primary == DiagnosisCode::ToneContourWrong && self.secondary.is_empty()
    }
}

fn triggered(evidence: &Evidence, kind: SkillKind, thresholds: Thresholds) -> Vec<DiagnosisCode> {
    let mut codes = Vec::new();
    let entering_missing = kind == SkillKind::Entering
        && evidence.checked_coda == Some(false)
        && evidence.duration_ratio.is_some_and(|ratio| ratio < 0.70);
    if entering_missing {
        codes.push(DiagnosisCode::EnteringMissing);
    }
    if !entering_missing && duration_outside(evidence.duration_ratio, kind, thresholds) {
        codes.push(DiagnosisCode::DurationWrong);
    }
    if evidence.voicing_confident && evidence.voicing_ok == Some(false) {
        codes.push(DiagnosisCode::VoicingWrong);
    }
    let register_out = evidence
        .register_shift
        .is_some_and(|shift| shift.abs() > thresholds.register_tolerance);
    let shape_out = evidence.shape_ok == Some(false);
    if register_out && !shape_out {
        codes.push(DiagnosisCode::ToneRegisterWrong);
    }
    if shape_out && !register_out {
        codes.push(DiagnosisCode::ToneContourWrong);
    }
    if shape_out && register_out {
        // Register is the primary; the shape goes to secondary.
        codes.push(DiagnosisCode::ToneRegisterWrong);
        codes.push(DiagnosisCode::ToneContourWrong);
    }
    if evidence
        .timing_distance
        .is_some_and(|distance| distance > thresholds.timing_limit)
    {
        codes.push(DiagnosisCode::ToneTimingWrong);
    }
    codes
}

fn duration_outside(ratio: Option<f64>, kind: SkillKind, thresholds: Thresholds) -> bool {
    let Some(ratio) = ratio else {
        return false;
    };
    match kind {
        SkillKind::Entering => {
            !(thresholds.entering_low..=thresholds.entering_high).contains(&ratio)
        }
        SkillKind::Loose => ratio > thresholds.loose_max_ratio,
    }
}

/// Run the decision table.
#[must_use]
pub fn decide(evidence: &Evidence, kind: SkillKind, thresholds: Thresholds) -> Decision {
    if evidence.refused {
        return Decision {
            primary: DiagnosisCode::NotEvaluable,
            secondary: Vec::new(),
        };
    }
    let mut codes = triggered(evidence, kind, thresholds);
    if codes.is_empty() {
        return Decision {
            primary: DiagnosisCode::ToneContourWrong,
            secondary: Vec::new(),
        };
    }
    codes.sort_by_key(|code| code.priority());
    codes.dedup();
    let primary = codes[0];
    Decision {
        primary,
        secondary: codes.into_iter().skip(1).collect(),
    }
}

/// Whether the primary is the expected code for the label.
#[must_use]
pub fn matches(decision: &Decision, expected: DiagnosisCode) -> bool {
    decision.primary == expected
}

/// The refusal reason the UI should show, if any (HC-11).
#[must_use]
pub fn refusal_label(reason: &str) -> &'static str {
    match reason {
        "snr" => "环境噪声太大",
        "voiced" => "没有检测到足够的嗓音",
        "clipping" => "录音过载削波",
        "duration" => "录音时长不合适",
        _ => "信号不可评",
    }
}
