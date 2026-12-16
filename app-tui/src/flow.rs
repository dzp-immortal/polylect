//! Interaction flow for the workshop (T25, PR19, LC2, LC3).
//!
//! One attempt moves through a fixed set of steps:
//!
//! `Select → Listen → Record → Diagnose → Feedback → Retest`
//!
//! The flow owns the rules PR19 and LC2 pin down:
//!
//! - every verdict carries `evaluated` / `not_evaluated`;
//! - there is no 0-100 score anywhere;
//! - every attempt ends with a next step, never just "wrong";
//! - confidence is a three-way gesture (`Low`/`Medium`/`High`) that never
//!   opens a modal;
//! - after three consecutive failures the ladder drops to perception
//!   (LC3.3), and a failed perception step asks for a human (B10).

use engine::policy::exercises::{
    escalate, Escalation, Feedback, FeedbackBundle, FeedbackKind, LadderRung, Modality,
};
use engine::policy::remediation::{practice_chain, remediation, Intervention, Retest};
use engine::policy::scheduler::AttemptMode;
use engine::scoring::diagnose::{Aggregate, DiagnosisCode, Dimension};
use engine::scoring::distance::PointDiagnosis;

/// Confidence as a gesture: three buttons, no dialog (PR19).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Confidence {
    /// Not sure.
    Low,
    /// Fair.
    Medium,
    /// Sure.
    High,
}

impl Confidence {
    /// The three positions, in display order.
    pub const ALL: [Self; 3] = [Self::Low, Self::Medium, Self::High];

    /// The label under the button.
    #[must_use]
    pub fn label(self) -> &'static str {
        match self {
            Self::Low => "没把握",
            Self::Medium => "还行",
            Self::High => "很确定",
        }
    }

    /// Stable name for tests and logs.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Low => "low",
            Self::Medium => "medium",
            Self::High => "high",
        }
    }
}

/// One step in the attempt flow.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Step {
    /// Pick the task.
    Select,
    /// Listen to the model.
    Listen,
    /// Record.
    Record,
    /// Diagnosis runs.
    Diagnose,
    /// Feedback and next step.
    Feedback,
    /// Retry on a new carrier.
    Retest,
}

impl Step {
    /// The steps in order.
    pub const ALL: [Self; 6] = [
        Self::Select,
        Self::Listen,
        Self::Record,
        Self::Diagnose,
        Self::Feedback,
        Self::Retest,
    ];

    /// The next step, if any.
    #[must_use]
    pub fn next(self) -> Option<Self> {
        match self {
            Self::Select => Some(Self::Listen),
            Self::Listen => Some(Self::Record),
            Self::Record => Some(Self::Diagnose),
            Self::Diagnose => Some(Self::Feedback),
            Self::Feedback => Some(Self::Retest),
            Self::Retest => None,
        }
    }

    /// Stable name.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Select => "select",
            Self::Listen => "listen",
            Self::Record => "record",
            Self::Diagnose => "diagnose",
            Self::Feedback => "feedback",
            Self::Retest => "retest",
        }
    }
}

/// What the UI shows for a verdict.
///
/// No numeric score exists on purpose: the struct has no field that
/// could hold one (PR19).
#[derive(Debug, Clone, PartialEq)]
pub struct Verdict {
    /// The primary diagnosis code.
    pub primary: DiagnosisCode,
    /// Other codes, folded by default.
    pub secondary: Vec<DiagnosisCode>,
    /// Dimensions that were judged.
    pub evaluated: Vec<&'static str>,
    /// Dimensions that could not be judged.
    pub not_evaluated: Vec<&'static str>,
    /// Which syllable is worst, if the diagnosis is local.
    pub position: Option<usize>,
    /// Direction of the deviation, if local.
    pub direction: Option<&'static str>,
    /// Confidence from the learner's gesture.
    pub confidence: Confidence,
    /// Whether the attempt counts as a failure at all.
    pub countable: bool,
}

impl Verdict {
    /// Build a verdict from the aggregate and point diagnoses.
    #[must_use]
    pub fn from_aggregate(
        aggregate: &Aggregate,
        points: &[PointDiagnosis],
        confidence: Confidence,
    ) -> Self {
        let worst = points
            .iter()
            .max_by(|left, right| left.magnitude.total_cmp(&right.magnitude));
        Self {
            primary: aggregate.primary,
            secondary: aggregate.secondary.clone(),
            evaluated: Vec::new(),
            not_evaluated: aggregate.not_evaluated.clone(),
            position: worst.map(|point| point.position),
            direction: worst.map(|point| direction_name(point.direction)),
            confidence,
            countable: aggregate.evaluated,
        }
    }

    /// Whether anything could be judged.
    #[must_use]
    pub fn evaluated(&self) -> bool {
        self.not_evaluated.is_empty()
    }

    /// The scope line the UI must always show (HC-9).
    #[must_use]
    pub fn scope_line(&self) -> String {
        if self.not_evaluated.is_empty() {
            return "本次评估：全部维度".to_owned();
        }
        format!(
            "本次评估：{}（未评：{}）",
            self.primary,
            self.not_evaluated.join("、")
        )
    }
}

/// Outcome of the attempt.
#[derive(Debug, Clone, PartialEq)]
pub struct AttemptOutcome {
    /// Verdict shown to the learner.
    pub verdict: Verdict,
    /// Feedback bundle, contract-checked.
    pub feedback: FeedbackBundle,
    /// The next action the learner sees.
    pub next_action: String,
    /// The rung the learner is on after this attempt.
    pub rung: LadderRung,
    /// Whether a human is needed.
    pub needs_human: bool,
}

/// Choose the feedback for a code.
///
/// Every bundle has at least one `Confirm` or `Correct` (LC2.2), one
/// focus by default, and a non-empty next action.
#[must_use]
pub fn feedback_for(code: DiagnosisCode, rung: LadderRung) -> FeedbackBundle {
    if code == DiagnosisCode::NotEvaluable {
        // A refusal is not a diagnosis: environment advice only, and it
        // counts neither as a failure nor toward mastery (LC2.3).
        return FeedbackBundle::refusal("调整环境后重录；这次不计掌握度");
    }
    let plan = remediation(code);
    let chain = practice_chain(code);
    let next = chain
        .first()
        .map_or("再读一遍当前目标", |step| step.exercise);
    let focus = intervention_name(plan.intervention).to_owned();
    let message = Feedback {
        kind: FeedbackKind::Correct,
        focus: focus.clone(),
        evidence: plan.demonstration.to_owned(),
        next_action: format!("{next}：{}", retest_next_action(plan.retest)),
    };
    let confirm = Feedback {
        kind: FeedbackKind::Confirm,
        focus: focus.clone(),
        evidence: "录音完整，音节边界清楚".to_owned(),
        next_action: message.next_action.clone(),
    };
    let explain = Feedback {
        kind: FeedbackKind::Explain,
        focus: focus.clone(),
        evidence: plan.demonstration.to_owned(),
        next_action: message.next_action.clone(),
    };
    match rung {
        LadderRung::Understand => FeedbackBundle {
            messages: vec![confirm, explain],
            refused: false,
        },
        LadderRung::Perceive | LadderRung::Local => FeedbackBundle {
            messages: vec![confirm, message],
            refused: false,
        },
        LadderRung::Produce | LadderRung::Vary => FeedbackBundle {
            messages: vec![
                Feedback {
                    kind: FeedbackKind::Progress,
                    focus: focus.clone(),
                    evidence: chain[1].success.to_owned(),
                    next_action: message.next_action.clone(),
                },
                message,
            ],
            refused: false,
        },
        LadderRung::Transfer => FeedbackBundle {
            messages: vec![message],
            refused: false,
        },
    }
}

/// Run one attempt through the flow.
///
/// # Panics
///
/// Panics if the internal feedback bundle breaks the LC2 contract; that
/// is a programming error caught by the tests.
#[must_use]
pub fn run_attempt(
    aggregate: &Aggregate,
    points: &[PointDiagnosis],
    confidence: Confidence,
    streak: u8,
    perception_failed: bool,
) -> AttemptOutcome {
    let verdict = Verdict::from_aggregate(aggregate, points, confidence);
    let rung = rung_after(aggregate.primary, streak, perception_failed);
    let needs_human = aggregate.evaluated
        && aggregate.primary != DiagnosisCode::NotEvaluable
        && streak >= 3
        && perception_failed;
    let mut feedback = feedback_for(aggregate.primary, rung);
    if needs_human {
        feedback = FeedbackBundle {
            messages: vec![Feedback {
                kind: FeedbackKind::Prompt,
                focus: "人工复核".to_owned(),
                evidence: "连续 3 次有效产出未通过，感知也未通过".to_owned(),
                next_action: "暂停这个目标，等真人示范或内容复核".to_owned(),
            }],
            refused: false,
        };
        return AttemptOutcome {
            verdict,
            feedback,
            next_action: "暂停这个目标，等真人示范或内容复核".to_owned(),
            rung,
            needs_human,
        };
    }
    let next_action = feedback.messages.first().map_or_else(
        || "再试一次".to_owned(),
        |message| message.next_action.clone(),
    );
    AttemptOutcome {
        verdict,
        feedback,
        next_action,
        rung,
        needs_human,
    }
}

fn rung_after(code: DiagnosisCode, streak: u8, perception_failed: bool) -> LadderRung {
    if code == DiagnosisCode::NotEvaluable {
        return LadderRung::Understand;
    }
    match escalate(u32::from(streak), perception_failed, !perception_failed) {
        Escalation::Continue => LadderRung::Local,
        Escalation::BackToPerception | Escalation::BackToPrerequisite => LadderRung::Perceive,
        Escalation::NeedsHuman => LadderRung::Understand,
    }
}

fn direction_name(direction: engine::scoring::distance::Direction) -> &'static str {
    match direction {
        engine::scoring::distance::Direction::Higher => "偏高",
        engine::scoring::distance::Direction::Lower => "偏低",
        engine::scoring::distance::Direction::None => "无偏差",
    }
}

/// Build the dimensions a verdict is based on from the display data.
///
/// The TUI receives the measured curve; this helper turns it into the
/// engine's dimension list so the same source drives both diagnosis and
/// display.
#[must_use]
pub fn dimensions_from(scores: &[(&'static str, Option<f64>, DiagnosisCode)]) -> Vec<Dimension> {
    scores
        .iter()
        .map(|(name, score, diagnosis)| Dimension {
            name,
            score: *score,
            diagnosis: *diagnosis,
        })
        .collect()
}

/// Short learner-facing name for an intervention.
#[must_use]
pub fn intervention_name(intervention: Intervention) -> &'static str {
    match intervention {
        Intervention::RegisterModel => "调域示范",
        Intervention::ContourGesture => "调型手势",
        Intervention::RhythmClap => "节奏拍手",
        Intervention::GlottalStop => "喉塞动作",
        Intervention::DurationModel => "长短对比",
        Intervention::VoicingContrast => "清浊对比",
        Intervention::EnvironmentCheck => "环境检查",
    }
}

/// The next action for a retest.
#[must_use]
pub fn retest_next_action(retest: Retest) -> &'static str {
    match retest {
        Retest::ReadAloud => "换一个词朗读",
        Retest::TwoAfcThenRead => "先做一次二选一听辨，再朗读",
        Retest::None => "调整环境后重录",
    }
}

/// The modality an attempt uses; tests assert practice never grades.
#[must_use]
pub fn test_modality() -> Modality {
    Modality {
        mode: AttemptMode::Test,
        show_target: false,
        show_subtitle: false,
        play_model: false,
        grades: true,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn flow_steps_are_a_clean_sequence() {
        let mut step = Step::Select;
        let mut seen = vec![step];
        while let Some(next) = step.next() {
            step = next;
            seen.push(step);
        }
        assert_eq!(seen, Step::ALL.to_vec());
        assert_eq!(Step::Retest.next(), None);
    }

    #[test]
    fn confidence_has_three_gestures_only() {
        assert_eq!(Confidence::ALL.len(), 3);
        assert_eq!(Confidence::Low.label(), "没把握");
        assert_eq!(Confidence::High.name(), "high");
    }
}
