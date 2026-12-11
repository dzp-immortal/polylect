//! Remediation: one intervention per diagnosis code, with a demonstration,
//! a retest and a three-step practice chain (PR12, 23-diagnosis-remediation 5).

use crate::scoring::diagnose::DiagnosisCode;

/// What the learner should practise after a diagnosis.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Intervention {
    /// High/low register models with minimal pairs.
    RegisterModel,
    /// Tone whistle plus a gesture, then reproduce.
    ContourGesture,
    /// Rhythm clapping with a duration template.
    RhythmClap,
    /// Glottal stop action with short syllables and perception first.
    GlottalStop,
    /// Duration model with checked/loose contrast listening.
    DurationModel,
    /// VOT and breathiness perception with minimal pairs.
    VoicingContrast,
    /// Environment and microphone advice; nothing is recorded.
    EnvironmentCheck,
}

/// What evidence the retest should produce.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Retest {
    /// Same skill, read aloud.
    ReadAloud,
    /// Two-alternative perception, then read.
    TwoAfcThenRead,
    /// Nothing to retest; the attempt did not count.
    None,
}

/// The full remediation for one code.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Remediation {
    /// The intervention.
    pub intervention: Intervention,
    /// The demonstration medium.
    pub demonstration: &'static str,
    /// The retest kind.
    pub retest: Retest,
}

/// Look up the remediation for a code.
#[must_use]
pub fn remediation(code: DiagnosisCode) -> Remediation {
    match code {
        DiagnosisCode::ToneRegisterWrong => Remediation {
            intervention: Intervention::RegisterModel,
            demonstration: "目标调域的单音节（高低两档）",
            retest: Retest::ReadAloud,
        },
        DiagnosisCode::ToneContourWrong => Remediation {
            intervention: Intervention::ContourGesture,
            demonstration: "正确调型曲线 + 箭头手势",
            retest: Retest::ReadAloud,
        },
        DiagnosisCode::ToneTimingWrong => Remediation {
            intervention: Intervention::RhythmClap,
            demonstration: "前后字时长比",
            retest: Retest::ReadAloud,
        },
        DiagnosisCode::EnteringMissing => Remediation {
            intervention: Intervention::GlottalStop,
            demonstration: "入声短促样本",
            retest: Retest::TwoAfcThenRead,
        },
        DiagnosisCode::DurationWrong => Remediation {
            intervention: Intervention::DurationModel,
            demonstration: "入声/舒声对比",
            retest: Retest::ReadAloud,
        },
        DiagnosisCode::VoicingWrong => Remediation {
            intervention: Intervention::VoicingContrast,
            demonstration: "清/浊最小对立",
            retest: Retest::TwoAfcThenRead,
        },
        DiagnosisCode::NotEvaluable => Remediation {
            intervention: Intervention::EnvironmentCheck,
            demonstration: "无",
            retest: Retest::None,
        },
    }
}

/// A practice-chain step.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ChainStep {
    /// Exercise kind name.
    pub exercise: &'static str,
    /// Carrier: syllable, word or frame.
    pub carrier: &'static str,
    /// What counts as success.
    pub success: &'static str,
}

/// The three-step chain for a code.
///
/// Every chain ends on a different carrier than the one before it, so the
/// last step is a change of carrier rather than a repeat (LC3.3).
#[must_use]
pub fn practice_chain(code: DiagnosisCode) -> [ChainStep; 3] {
    match code {
        DiagnosisCode::ToneRegisterWrong => chain(
            ("Predict", "syllable", "能指出目标调域是高还是低"),
            ("ReadAloud", "syllable", "单字调域在 ±2.5 半音内"),
            ("FrameProduce", "frame", "固定句式里保持调域"),
        ),
        DiagnosisCode::ToneContourWrong => chain(
            ("Predict", "syllable", "能选出正确调型"),
            ("ReadAloud", "word", "词内调型方向正确"),
            ("MeaningProduce", "frame", "意义线索下仍保持调型"),
        ),
        DiagnosisCode::ToneTimingWrong => chain(
            ("FixError", "syllable", "能找到节奏错的位置"),
            ("ReadAloud", "word", "词内时长分配正确"),
            ("FrameProduce", "frame", "句内节奏正确"),
        ),
        DiagnosisCode::EnteringMissing => chain(
            ("TwoAfc", "syllable", "能分辨入声与舒声"),
            ("ReadAloud", "word", "结尾有突然关断"),
            ("MeaningProduce", "frame", "句子里仍能收住"),
        ),
        DiagnosisCode::DurationWrong => chain(
            ("MinimalPair", "syllable", "能分辨长短对比"),
            ("ReadAloud", "word", "时长比 0.40–0.60"),
            ("FrameProduce", "frame", "句内时长稳定"),
        ),
        DiagnosisCode::VoicingWrong => chain(
            ("MinimalPair", "syllable", "能分辨清浊"),
            ("ReadAloud", "word", "清浊与目标一致"),
            ("MeaningProduce", "frame", "意义产出时清浊正确"),
        ),
        DiagnosisCode::NotEvaluable => chain(
            ("Pretest", "syllable", "重新录制后信号可评"),
            ("ReadAloud", "word", "噪声与爆音在阈值内"),
            ("FrameProduce", "frame", "长句也能评"),
        ),
    }
}

fn chain(
    first: (&'static str, &'static str, &'static str),
    second: (&'static str, &'static str, &'static str),
    third: (&'static str, &'static str, &'static str),
) -> [ChainStep; 3] {
    [step(first), step(second), step(third)]
}

fn step((exercise, carrier, success): (&'static str, &'static str, &'static str)) -> ChainStep {
    ChainStep {
        exercise,
        carrier,
        success,
    }
}

/// Whether the chain moves to a new carrier at the end.
#[must_use]
pub fn chain_ends_on_new_carrier(code: DiagnosisCode) -> bool {
    let chain = practice_chain(code);
    chain[2].carrier != chain[0].carrier && chain[2].carrier != chain[1].carrier
}

/// Whether every code has a remediation and a chain covering every kind.
#[must_use]
pub fn coverage_ok() -> bool {
    DiagnosisCode::ALL.iter().all(|code| {
        !remediation(*code).demonstration.is_empty() && chain_ends_on_new_carrier(*code)
    })
}

/// A retest record.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RetestOutcome {
    /// The code the first attempt produced.
    pub code: DiagnosisCode,
    /// Whether the retest passed.
    pub passed: bool,
}

impl RetestOutcome {
    /// Whether the intervention cleared the issue.
    #[must_use]
    pub fn cleared(&self) -> bool {
        self.code != DiagnosisCode::NotEvaluable && self.passed
    }
}
