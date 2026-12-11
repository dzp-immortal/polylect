//! Exercise kinds, feedback contract and the practice ladder (PR15, LC2–LC4).
//!
//! Three groups with different constraints:
//!
//! * perception — `Pretest`, `TwoAfc`, `Predict`, `FixError`, `MinimalPair`,
//!   `Shadow`;
//! * comprehension/interaction — `Comprehend`, `RepairRespond`;
//! * production — `ReadAloud`, `MeaningProduce`, `AudioRepeat`,
//!   `FrameProduce`, `ScenarioTask`.
//!
//! Practice and test are separate modes: practice may show the target
//! curve, subtitles or a live curve but can never produce a review grade;
//! a test hides the support and changes carrier.
//!
//! Feedback contract: every attempt gets at least one `Confirm` or
//! `Correct`, exactly one primary focus, and a non-empty `next_action`.
//! A refusal suggests fixing the environment and counts neither as a
//! failure nor toward mastery.

use crate::policy::scheduler::AttemptMode;

/// The exercise kinds from PR15.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum ExerciseKind {
    /// Guess before reveal.
    Pretest,
    /// Two-alternative forced choice.
    TwoAfc,
    /// Predict the contour.
    Predict,
    /// Find the error position.
    FixError,
    /// Minimal pair; always paired in data.
    MinimalPair,
    /// Listen and repeat.
    Shadow,
    /// Understand a short dialogue.
    Comprehend,
    /// Respond to a pre-recorded new turn.
    RepairRespond,
    /// Read characters aloud.
    ReadAloud,
    /// Produce the word from meaning or image.
    MeaningProduce,
    /// Repeat from audio only.
    AudioRepeat,
    /// Frame plus slot substitution.
    FrameProduce,
    /// Scenario task, human rubric.
    ScenarioTask,
}

/// The three exercise groups.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ExerciseGroup {
    /// Perception.
    Perception,
    /// Comprehension and interaction.
    Interaction,
    /// Production.
    Production,
}

impl ExerciseKind {
    /// Every kind, in a stable order.
    pub const ALL: [Self; 13] = [
        Self::Pretest,
        Self::TwoAfc,
        Self::Predict,
        Self::FixError,
        Self::MinimalPair,
        Self::Shadow,
        Self::Comprehend,
        Self::RepairRespond,
        Self::ReadAloud,
        Self::MeaningProduce,
        Self::AudioRepeat,
        Self::FrameProduce,
        Self::ScenarioTask,
    ];

    /// The group this kind belongs to.
    #[must_use]
    pub fn group(self) -> ExerciseGroup {
        match self {
            Self::Pretest
            | Self::TwoAfc
            | Self::Predict
            | Self::FixError
            | Self::MinimalPair
            | Self::Shadow => ExerciseGroup::Perception,
            Self::Comprehend | Self::RepairRespond => ExerciseGroup::Interaction,
            Self::ReadAloud
            | Self::MeaningProduce
            | Self::AudioRepeat
            | Self::FrameProduce
            | Self::ScenarioTask => ExerciseGroup::Production,
        }
    }

    /// Whether this kind needs real human audio (PR15).
    #[must_use]
    pub fn needs_real_audio(self) -> bool {
        matches!(self, Self::Shadow | Self::TwoAfc)
    }

    /// Whether this kind may use synthetic tones.
    #[must_use]
    pub fn allows_synthetic(self) -> bool {
        matches!(
            self,
            Self::Pretest | Self::Predict | Self::FixError | Self::MinimalPair
        )
    }

    /// Whether this kind is a production exercise for the 30% quota.
    #[must_use]
    pub fn is_production(self) -> bool {
        self.group() == ExerciseGroup::Production
    }

    /// Stable name for reports.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Pretest => "Pretest",
            Self::TwoAfc => "TwoAfc",
            Self::Predict => "Predict",
            Self::FixError => "FixError",
            Self::MinimalPair => "MinimalPair",
            Self::Shadow => "Shadow",
            Self::Comprehend => "Comprehend",
            Self::RepairRespond => "RepairRespond",
            Self::ReadAloud => "ReadAloud",
            Self::MeaningProduce => "MeaningProduce",
            Self::AudioRepeat => "AudioRepeat",
            Self::FrameProduce => "FrameProduce",
            Self::ScenarioTask => "ScenarioTask",
        }
    }
}

/// What the learner sees in each mode.
// Four independent visibility switches: naming each one is clearer than
// a bitmask here, and they are read in different places.
#[allow(clippy::struct_excessive_bools)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Modality {
    /// Practice or test.
    pub mode: AttemptMode,
    /// Whether the target curve is shown.
    pub show_target: bool,
    /// Whether subtitles are shown.
    pub show_subtitle: bool,
    /// Whether any model/demo plays before the attempt.
    pub play_model: bool,
    /// Whether the attempt may enter a review grade.
    pub grades: bool,
}

impl Modality {
    /// Practice: support is visible, no grade.
    #[must_use]
    pub fn practice() -> Self {
        Self {
            mode: AttemptMode::Practice,
            show_target: true,
            show_subtitle: true,
            play_model: true,
            grades: false,
        }
    }

    /// Test: support hidden, grade allowed.
    #[must_use]
    pub fn test() -> Self {
        Self {
            mode: AttemptMode::Test,
            show_target: false,
            show_subtitle: false,
            play_model: false,
            grades: true,
        }
    }

    /// Whether a review grade may be written from this modality.
    #[must_use]
    pub fn may_grade(&self) -> bool {
        self.mode == AttemptMode::Test && self.grades && !self.show_target
    }
}

/// Feedback kinds (LC2.2).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum FeedbackKind {
    /// Confirm what went right.
    Confirm,
    /// Correct one main error.
    Correct,
    /// Explain the rule or action.
    Explain,
    /// Ask the learner to judge.
    Prompt,
    /// Compare with last time.
    Progress,
}

impl FeedbackKind {
    /// Stable name.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Confirm => "Confirm",
            Self::Correct => "Correct",
            Self::Explain => "Explain",
            Self::Prompt => "Prompt",
            Self::Progress => "Progress",
        }
    }
}

/// One feedback message.
#[derive(Debug, Clone, PartialEq)]
pub struct Feedback {
    /// Which kind.
    pub kind: FeedbackKind,
    /// The single primary focus.
    pub focus: String,
    /// What the judgement was based on.
    pub evidence: String,
    /// What the learner should do next; never empty.
    pub next_action: String,
}

/// A complete attempt's feedback.
#[derive(Debug, Clone, PartialEq)]
pub struct FeedbackBundle {
    /// Messages, first one shown by default.
    pub messages: Vec<Feedback>,
    /// When true the attempt is a refusal; it counts neither as failure
    /// nor toward mastery.
    pub refused: bool,
}

/// Errors from the feedback contract.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FeedbackError {
    /// No message at all.
    Empty,
    /// Neither Confirm nor Correct is present.
    NoConfirmOrCorrect,
    /// `next_action` is empty.
    NoNextAction(String),
    /// More than one distinct focus is visible by default.
    MultipleFoci(Vec<String>),
}

impl FeedbackBundle {
    /// Validate the contract (LC2.2, HC-25).
    ///
    /// # Errors
    ///
    /// Returns [`FeedbackError`] when the bundle breaks the contract.
    pub fn validate(&self) -> Result<(), FeedbackError> {
        if self.messages.is_empty() {
            return Err(FeedbackError::Empty);
        }
        if !self
            .messages
            .iter()
            .any(|message| matches!(message.kind, FeedbackKind::Confirm | FeedbackKind::Correct))
        {
            return Err(FeedbackError::NoConfirmOrCorrect);
        }
        for message in &self.messages {
            if message.next_action.trim().is_empty() {
                return Err(FeedbackError::NoNextAction(message.kind.name().to_owned()));
            }
        }
        let mut foci: Vec<String> = Vec::new();
        for message in &self.messages {
            if !foci.iter().any(|focus| focus == &message.focus) {
                foci.push(message.focus.clone());
            }
        }
        if foci.len() > 1 && !self.refused {
            return Err(FeedbackError::MultipleFoci(foci));
        }
        Ok(())
    }

    /// The one focus shown by default.
    #[must_use]
    pub fn primary_focus(&self) -> Option<&str> {
        self.messages.first().map(|message| message.focus.as_str())
    }

    /// Build a refusal: environment advice only, no diagnosis.
    #[must_use]
    pub fn refusal(next_action: &str) -> Self {
        Self {
            messages: vec![Feedback {
                kind: FeedbackKind::Correct,
                focus: "environment".to_owned(),
                evidence: "signal refused by the gate".to_owned(),
                next_action: next_action.to_owned(),
            }],
            refused: true,
        }
    }
}

/// One rung of the practice ladder (LC3.1).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum LadderRung {
    /// Demonstration and understanding.
    Understand,
    /// Perceptual discrimination.
    Perceive,
    /// Local action.
    Local,
    /// Whole production.
    Produce,
    /// Variation across carrier/speaker/speed.
    Vary,
    /// Unsupported transfer test.
    Transfer,
}

impl LadderRung {
    /// The rungs in order.
    pub const ALL: [Self; 6] = [
        Self::Understand,
        Self::Perceive,
        Self::Local,
        Self::Produce,
        Self::Vary,
        Self::Transfer,
    ];

    /// Stable name.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Understand => "understand",
            Self::Perceive => "perceive",
            Self::Local => "local",
            Self::Produce => "produce",
            Self::Vary => "vary",
            Self::Transfer => "transfer",
        }
    }

    /// The next rung, if any.
    #[must_use]
    pub fn next(self) -> Option<Self> {
        match self {
            Self::Understand => Some(Self::Perceive),
            Self::Perceive => Some(Self::Local),
            Self::Local => Some(Self::Produce),
            Self::Produce => Some(Self::Vary),
            Self::Vary => Some(Self::Transfer),
            Self::Transfer => None,
        }
    }

    /// Where a failure sends the learner (LC3.3).
    #[must_use]
    pub fn fail_to(self) -> Self {
        match self {
            Self::Understand | Self::Perceive => Self::Understand,
            Self::Local | Self::Transfer => Self::Perceive,
            Self::Produce => Self::Local,
            Self::Vary => Self::Produce,
        }
    }
}

/// Which rung an exercise kind belongs to.
#[must_use]
pub fn rung_for(kind: ExerciseKind) -> LadderRung {
    match kind {
        ExerciseKind::Pretest | ExerciseKind::Shadow => LadderRung::Understand,
        ExerciseKind::TwoAfc | ExerciseKind::MinimalPair | ExerciseKind::Comprehend => {
            LadderRung::Perceive
        }
        ExerciseKind::Predict | ExerciseKind::FixError => LadderRung::Local,
        ExerciseKind::ReadAloud
        | ExerciseKind::MeaningProduce
        | ExerciseKind::AudioRepeat
        | ExerciseKind::RepairRespond => LadderRung::Produce,
        ExerciseKind::FrameProduce => LadderRung::Vary,
        ExerciseKind::ScenarioTask => LadderRung::Transfer,
    }
}

/// The escalation the ladder requires after repeated failure (LC3.3).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Escalation {
    /// Keep going at the current rung.
    Continue,
    /// Go back one rung (perception).
    BackToPerception,
    /// Go back to the prerequisite.
    BackToPrerequisite,
    /// Nothing left to try; needs a human.
    NeedsHuman,
}

/// Escalate after failures at a rung.
///
/// Three consecutive failures send the learner back to perception; three
/// further failures at perception send them to the prerequisite; if the
/// prerequisite also fails, the stop condition is `needs-human`.
#[must_use]
pub fn escalate(
    consecutive_failures: u32,
    at_perception: bool,
    prerequisite_ok: bool,
) -> Escalation {
    if consecutive_failures < 3 {
        return Escalation::Continue;
    }
    if !at_perception {
        return Escalation::BackToPerception;
    }
    if prerequisite_ok {
        return Escalation::BackToPerception;
    }
    Escalation::NeedsHuman
}

/// The share of production exercises that must be `MeaningProduce` (HC-17).
pub const MEANING_PRODUCE_QUOTA: f64 = 0.30;

/// Errors from the production quota.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum QuotaError {
    /// A production exercise that is only reading characters.
    NoProduction,
    /// The quota is not met.
    BelowQuota { actual: f64, required: f64 },
}

/// Check the 30% meaning-production quota.
///
/// # Errors
///
/// Returns [`QuotaError`] when there are no production exercises or the
/// share is below the quota.
pub fn check_meaning_quota(kinds: &[ExerciseKind]) -> Result<f64, QuotaError> {
    let production: Vec<ExerciseKind> = kinds
        .iter()
        .copied()
        .filter(|kind| kind.is_production())
        .collect();
    if production.is_empty() {
        return Err(QuotaError::NoProduction);
    }
    let meaning = production
        .iter()
        .filter(|kind| **kind == ExerciseKind::MeaningProduce)
        .count();
    let share = meaning as f64 / production.len() as f64;
    if share < MEANING_PRODUCE_QUOTA {
        return Err(QuotaError::BelowQuota {
            actual: share,
            required: MEANING_PRODUCE_QUOTA,
        });
    }
    Ok(share)
}

/// Whether a test attempt keeps the support hidden and changes carrier.
///
/// `practice_carrier` and `test_carrier` must differ, and the modality
/// must not show the target (LC3.3).
#[must_use]
pub fn is_valid_transfer(practice_carrier: &str, test_carrier: &str, modality: &Modality) -> bool {
    practice_carrier != test_carrier && !modality.show_target && !modality.show_subtitle
}
