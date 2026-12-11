//! Meaning-first production: cue selection, latency and the 30% quota (PR3).
//!
//! `MeaningProduce` takes a gloss or an image and asks for the word. Seeing
//! the characters and reading them aloud is `ReadAloud`, a different task
//! that does not count toward the meaning-production quota (HC-17).
//!
//! Every task records its cue, purpose and latency so a session can be
//! audited for the quota and for cue strength, and so the scheduler can
//! adjust difficulty later.

use crate::policy::exercises::ExerciseKind;

/// Task purpose (PR3).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TaskPurpose {
    /// Baseline placement.
    Placement,
    /// Instruction.
    Instruction,
    /// Review.
    Review,
    /// Transfer.
    Transfer,
}

/// The cue types from PR3.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CueType {
    /// The written form.
    Hanzi,
    /// Audio only.
    Audio,
    /// A gloss or definition.
    Meaning,
    /// A picture.
    Image,
    /// A scenario description.
    Scenario,
    /// A text prompt, e.g. a frame with a gap.
    TextPrompt,
}

/// One production task.
#[derive(Debug, Clone, PartialEq)]
pub struct ProductionTask {
    /// Task id.
    pub id: String,
    /// Exercise kind.
    pub kind: ExerciseKind,
    /// The cue shown.
    pub cue: CueType,
    /// Why the task runs.
    pub purpose: TaskPurpose,
    /// Measured response time, filled after the attempt.
    pub latency_ms: Option<u32>,
}

impl ProductionTask {
    /// Whether this kind is production at all.
    #[must_use]
    pub fn is_production(&self) -> bool {
        self.kind.is_production()
    }

    /// Whether this counts toward the meaning-production quota.
    ///
    /// Only `MeaningProduce` with a meaning or image cue counts. A
    /// `ReadAloud`, `AudioRepeat`, `FrameProduce` or `ScenarioTask` is
    /// production but not meaning production.
    #[must_use]
    pub fn counts_toward_meaning_quota(&self) -> bool {
        self.kind == ExerciseKind::MeaningProduce
            && matches!(self.cue, CueType::Meaning | CueType::Image)
    }

    /// Cue strength in `0..=1`; a hidden target is stronger.
    #[must_use]
    pub fn cue_strength(&self) -> f64 {
        match self.cue {
            CueType::Hanzi => 0.2,
            CueType::Audio => 0.4,
            CueType::TextPrompt => 0.5,
            CueType::Scenario => 0.6,
            CueType::Meaning => 0.8,
            CueType::Image => 0.9,
        }
    }

    /// Record the response latency.
    pub fn record_latency(&mut self, milliseconds: u32) {
        self.latency_ms = Some(milliseconds);
    }
}

/// A quota audit over a set of production tasks.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct QuotaAudit {
    /// Production tasks seen.
    pub production: usize,
    /// Those counting toward the meaning quota.
    pub meaning: usize,
    /// Meaning share of production.
    pub share: f64,
}

impl QuotaAudit {
    /// Whether the share meets the 30% quota.
    #[must_use]
    pub fn passes(&self) -> bool {
        self.production > 0 && self.share >= crate::policy::exercises::MEANING_PRODUCE_QUOTA
    }
}

/// Audit a task list for the meaning-production quota.
#[must_use]
pub fn audit(tasks: &[ProductionTask]) -> QuotaAudit {
    let production: Vec<&ProductionTask> =
        tasks.iter().filter(|task| task.is_production()).collect();
    let meaning = production
        .iter()
        .filter(|task| task.counts_toward_meaning_quota())
        .count();
    let share = if production.is_empty() {
        0.0
    } else {
        meaning as f64 / production.len() as f64
    };
    QuotaAudit {
        production: production.len(),
        meaning,
        share,
    }
}

/// Build a meaning-production task with a gloss cue.
#[must_use]
pub fn meaning_task(id: &str, purpose: TaskPurpose) -> ProductionTask {
    ProductionTask {
        id: id.to_owned(),
        kind: ExerciseKind::MeaningProduce,
        cue: CueType::Meaning,
        purpose,
        latency_ms: None,
    }
}

/// Build an image-cued production task.
#[must_use]
pub fn image_task(id: &str, purpose: TaskPurpose) -> ProductionTask {
    ProductionTask {
        id: id.to_owned(),
        kind: ExerciseKind::MeaningProduce,
        cue: CueType::Image,
        purpose,
        latency_ms: None,
    }
}

/// Build a read-aloud task; explicitly not part of the quota.
#[must_use]
pub fn read_aloud_task(id: &str, purpose: TaskPurpose) -> ProductionTask {
    ProductionTask {
        id: id.to_owned(),
        kind: ExerciseKind::ReadAloud,
        cue: CueType::Hanzi,
        purpose,
        latency_ms: None,
    }
}

/// Receptive evidence from a `Comprehend` task (PR3).
#[derive(Debug, Clone, PartialEq)]
pub struct ReceptiveEvidence {
    /// Whether the key information was answered correctly.
    pub correct: bool,
    /// Response time.
    pub latency_ms: u32,
    /// Whether the learner asked for a replay.
    pub requested_replay: bool,
}

impl ReceptiveEvidence {
    /// Receptive evidence is never a minimal-pair discrimination result.
    #[must_use]
    pub fn is_receptive() -> bool {
        true
    }
}

/// One repair attempt in a scripted branch (PR3).
#[derive(Debug, Clone, PartialEq)]
pub struct RepairEvidence {
    /// The learner understood the turn.
    pub understood: bool,
    /// Which strategy was used, e.g. `request_repeat`.
    pub strategy: String,
    /// Whether the repair worked.
    pub repaired: bool,
}

impl RepairEvidence {
    /// Scripted repair never needs ASR.
    #[must_use]
    pub fn needs_asr() -> bool {
        false
    }

    /// Whether the repair is complete.
    #[must_use]
    pub fn is_success(&self) -> bool {
        self.understood && self.repaired
    }
}

/// Cue strength the scheduler may use for difficulty.
#[must_use]
pub fn scheduler_cue_strength(task: &ProductionTask) -> f64 {
    task.cue_strength()
}
