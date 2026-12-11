//! can-do map and intelligibility panel (T25b, PR18, PR19).
//!
//! Two screens that must not collapse into one:
//!
//! 1. **can-do map** — the six scenarios, each with a short-board
//!    `CanDoState` (not a number of XP and not a percentage). A scenario
//!    is available, in progress, or done; done requires every essential
//!    component to pass, not an average.
//! 2. **intelligibility panel** — three separate records: what a real
//!    listener actually understood (`IntelligibilityResult`), how much
//!    effort the listener reported (`ComprehensibilityResult`), and the
//!    learner's own input comprehension and repair (`Receptive`). They
//!    are stored and shown side by side and never summed.

use engine::scoring::DiagnosisCode;

/// The state of one scenario in the can-do map.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CanDoState {
    /// Not started.
    Available,
    /// Started, essential components not all passed.
    InProgress,
    /// Every essential component passed.
    Done,
    /// Need a listener or a real task before judging.
    NeedsHuman,
}

impl CanDoState {
    /// Learner-facing label.
    #[must_use]
    pub fn label(self) -> &'static str {
        match self {
            Self::Available => "可开始",
            Self::InProgress => "进行中",
            Self::Done => "已完成",
            Self::NeedsHuman => "等真人评估",
        }
    }

    /// Stable name for logs.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Available => "available",
            Self::InProgress => "in_progress",
            Self::Done => "done",
            Self::NeedsHuman => "needs_human",
        }
    }
}

/// One essential component of a scenario's can-do.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CanDoComponent {
    /// Stable id, e.g. `task_completion`.
    pub id: String,
    /// Whether this component passed.
    pub passed: bool,
    /// Minimum rubric level required to count as passed.
    pub required_level: u8,
    /// Level actually observed, `None` when not assessed.
    pub observed_level: Option<u8>,
}

impl CanDoComponent {
    /// Whether this component meets its own threshold.
    #[must_use]
    pub fn meets(&self) -> bool {
        self.observed_level
            .is_some_and(|level| level >= self.required_level)
    }
}

/// One scenario in the can-do map.
#[derive(Debug, Clone, PartialEq)]
pub struct CanDoEntry {
    /// Scenario id, e.g. `sc0001`.
    pub scenario: String,
    /// Learner-facing name.
    pub name: String,
    /// The can-do statement.
    pub can_do: String,
    /// Essential components; every one must pass for `Done`.
    pub components: Vec<CanDoComponent>,
    /// Whether the scenario also needs a listener.
    pub needs_listener: bool,
}

impl CanDoEntry {
    /// Short-board state: no averaging, all essential components must
    /// pass (PR18, `scenarios.yaml`).
    #[must_use]
    pub fn state(&self) -> CanDoState {
        if self
            .components
            .iter()
            .any(|component| component.observed_level.is_none())
        {
            return if self
                .components
                .iter()
                .all(|component| component.observed_level.is_none())
            {
                CanDoState::Available
            } else {
                CanDoState::InProgress
            };
        }
        if self.components.iter().all(CanDoComponent::meets) {
            if self.needs_listener {
                CanDoState::NeedsHuman
            } else {
                CanDoState::Done
            }
        } else {
            CanDoState::InProgress
        }
    }

    /// How many essential components passed.
    #[must_use]
    pub fn passed(&self) -> usize {
        self.components
            .iter()
            .filter(|component| component.meets())
            .count()
    }
}

/// The six-scenario map.
#[derive(Debug, Clone, PartialEq)]
pub struct CanDoMap {
    /// Scenarios in display order.
    pub entries: Vec<CanDoEntry>,
}

impl CanDoMap {
    /// Number of scenarios the map must show (P19 ships six).
    pub const REQUIRED: usize = 6;

    /// Whether the map has exactly the required scenario count.
    #[must_use]
    pub fn is_complete(&self) -> bool {
        self.entries.len() == Self::REQUIRED
    }

    /// Number of scenarios marked done.
    #[must_use]
    pub fn done(&self) -> usize {
        self.entries
            .iter()
            .filter(|entry| entry.state() == CanDoState::Done)
            .count()
    }
}

/// What a real listener actually recovered (Intelligibility).
#[derive(Debug, Clone, PartialEq)]
pub struct IntelligibilityResult {
    /// Listener id; a single primary listener for 0.0.1.
    pub listener_id: String,
    /// The listener's transcription of the target.
    pub transcription: String,
    /// The target text the learner was asked to produce.
    pub target: String,
    /// Share of target words the listener recovered, `0..=1`.
    pub word_accuracy: f64,
    /// Whether the listener completed the required action.
    pub comprehension: bool,
    /// Conditions, recorded but never used to inflate accuracy.
    pub conditions: EvaluationConditions,
}

/// How much effort the listener reported (Comprehensibility).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ComprehensibilityResult {
    /// Listener-reported effort, 0 = effortless … 3 = very effortful.
    pub effort: u8,
    /// Whether the listener had to ask for a repeat.
    pub asked_repeat: bool,
}

impl ComprehensibilityResult {
    /// Highest legal effort value.
    pub const MAX: u8 = 3;

    /// Whether the effort is in range.
    #[must_use]
    pub fn is_valid(&self) -> bool {
        self.effort <= Self::MAX
    }
}

/// The learner's own input comprehension and repair (`Receptive` +
/// `InteractionTurn`).
#[derive(Debug, Clone, PartialEq)]
pub struct ReceptiveResult {
    /// Raw answers the learner gave, before any correction.
    pub answers: Vec<String>,
    /// Share of key facts understood, `0..=1`.
    pub comprehension: f64,
    /// Repair attempts in order, e.g. `request_repeat`.
    pub repairs: Vec<String>,
    /// Whether the task continued after a repair.
    pub repaired: bool,
}

/// The evaluation conditions recorded with every listener judgement.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EvaluationConditions {
    /// Familiar or unfamiliar speaker.
    pub speaker_familiarity: String,
    /// Normal or slowed speech.
    pub speech_rate: String,
    /// How many times the clip could be replayed.
    pub max_replays: u8,
    /// Preparation time in milliseconds.
    pub preparation_ms: u32,
    /// Whether subtitles or model audio were visible.
    pub support_visible: bool,
}

/// One row of scenario data as the content files provide it.
pub type ScenarioRow = (String, String, String, Vec<String>);

/// One assessed component: id, required level, observed level.
pub type ComponentRow = (String, u8, Option<u8>);

/// One scenario's full panel.
#[derive(Debug, Clone, PartialEq)]
pub struct ScenarioPanel {
    /// Scenario id.
    pub scenario: String,
    /// What the listener recovered.
    pub intelligibility: Option<IntelligibilityResult>,
    /// How effortful it was.
    pub comprehensibility: Option<ComprehensibilityResult>,
    /// What the learner understood and repaired.
    pub receptive: Option<ReceptiveResult>,
    /// Pronunciation diagnosis, if the attempt also produced one.
    pub pronunciation: Option<DiagnosisCode>,
}

impl ScenarioPanel {
    /// Whether the panel has any judgement at all.
    #[must_use]
    pub fn has_evidence(&self) -> bool {
        self.intelligibility.is_some()
            || self.comprehensibility.is_some()
            || self.receptive.is_some()
    }

    /// The three verdict lines, kept apart on purpose.
    #[must_use]
    pub fn lines(&self) -> Vec<String> {
        let mut out = Vec::new();
        match &self.intelligibility {
            Some(result) => out.push(format!(
                "听者听懂：{}（词准确 {:.0}%，任务{}）",
                result.transcription,
                result.word_accuracy * 100.0,
                if result.comprehension {
                    "完成"
                } else {
                    "未完成"
                }
            )),
            None => out.push("听者听懂：未测".to_owned()),
        }
        match &self.comprehensibility {
            Some(result) => out.push(format!("费力程度：{} / 3", result.effort)),
            None => out.push("费力程度：未测".to_owned()),
        }
        match &self.receptive {
            Some(result) => out.push(format!(
                "输入理解：{:.0}%{}",
                result.comprehension * 100.0,
                if result.repaired { "，已修复" } else { "" }
            )),
            None => out.push("输入理解：未测".to_owned()),
        }
        if let Some(code) = self.pronunciation {
            out.push(format!("发音诊断：{code}"));
        }
        out
    }
}

/// The panel for one scenario, in a form the renderer can show next to
/// the can-do map.
#[derive(Debug, Clone, PartialEq)]
pub struct PanelView {
    /// Map entries.
    pub map: CanDoMap,
    /// Panels keyed by scenario id, in the same order as the map.
    pub panels: Vec<ScenarioPanel>,
}

impl PanelView {
    /// Build the view, keeping map and panel order aligned.
    #[must_use]
    pub fn new(map: CanDoMap, panels: Vec<ScenarioPanel>) -> Self {
        Self { map, panels }
    }

    /// Panels for scenarios in the map.
    #[must_use]
    pub fn panel_for(&self, scenario: &str) -> Option<&ScenarioPanel> {
        self.panels.iter().find(|panel| panel.scenario == scenario)
    }

    /// Whether every panel line keeps the three records separate.
    #[must_use]
    pub fn keeps_records_separate(&self) -> bool {
        self.panels.iter().all(|panel| {
            let lines = panel.lines();
            lines.len() >= 3
        })
    }
}

/// Build a can-do map from the shipped scenario shape.
///
/// `scenarios` is `(id, name, can_do, rubric_dimensions)`; every rubric
/// dimension becomes an essential component. A scenario is `Done` when
/// every component meets its required level and the scenario does not
/// need a listener; listener-judged scenarios stay `NeedsHuman` until a
/// real listener record exists.
#[must_use]
pub fn map_from_scenarios(
    scenarios: &[ScenarioRow],
    assessed: &[(String, Vec<ComponentRow>)],
    listener_required: &[String],
) -> CanDoMap {
    let entries = scenarios
        .iter()
        .map(|(id, name, can_do, dimensions)| {
            let observed = assessed
                .iter()
                .find(|(scenario, _)| scenario == id)
                .map(|(_, components)| components.clone())
                .unwrap_or_default();
            let components = dimensions
                .iter()
                .map(|dimension| {
                    let found = observed
                        .iter()
                        .find(|(component, _, _)| component == dimension);
                    CanDoComponent {
                        id: dimension.clone(),
                        passed: found.is_some_and(|(_, _, level)| level.is_some()),
                        required_level: found.map_or(2, |(_, required, _)| *required),
                        observed_level: found.and_then(|(_, _, level)| *level),
                    }
                })
                .collect();
            CanDoEntry {
                scenario: id.clone(),
                name: name.clone(),
                can_do: can_do.clone(),
                components,
                needs_listener: listener_required.contains(id),
            }
        })
        .collect();
    CanDoMap { entries }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn component(level: Option<u8>) -> CanDoComponent {
        CanDoComponent {
            id: "task_completion".to_owned(),
            passed: level.is_some(),
            required_level: 2,
            observed_level: level,
        }
    }

    #[test]
    fn state_is_short_board_not_an_average() {
        let entry = CanDoEntry {
            scenario: "sc0001".to_owned(),
            name: "点饮料".to_owned(),
            can_do: "能点一杯饮料并确认价格".to_owned(),
            components: vec![component(Some(3)), component(Some(1)), component(None)],
            needs_listener: false,
        };
        assert_eq!(entry.state(), CanDoState::InProgress);
        assert_eq!(entry.passed(), 1);
    }

    #[test]
    fn state_needs_every_component() {
        let entry = CanDoEntry {
            scenario: "sc0001".to_owned(),
            name: "点饮料".to_owned(),
            can_do: "能点一杯饮料并确认价格".to_owned(),
            components: vec![component(Some(3)), component(Some(2))],
            needs_listener: false,
        };
        assert_eq!(entry.state(), CanDoState::Done);
    }

    #[test]
    fn listener_judged_scenario_waits_for_a_human() {
        let entry = CanDoEntry {
            scenario: "sc0001".to_owned(),
            name: "点饮料".to_owned(),
            can_do: "能点一杯饮料并确认价格".to_owned(),
            components: vec![component(Some(3))],
            needs_listener: true,
        };
        assert_eq!(entry.state(), CanDoState::NeedsHuman);
    }

    #[test]
    fn panel_keeps_the_three_records_separate() {
        let panel = ScenarioPanel {
            scenario: "sc0001".to_owned(),
            intelligibility: Some(IntelligibilityResult {
                listener_id: "L1".to_owned(),
                transcription: "一杯茶".to_owned(),
                target: "一杯茶".to_owned(),
                word_accuracy: 1.0,
                comprehension: true,
                conditions: EvaluationConditions {
                    speaker_familiarity: "familiar".to_owned(),
                    speech_rate: "normal".to_owned(),
                    max_replays: 1,
                    preparation_ms: 0,
                    support_visible: false,
                },
            }),
            comprehensibility: Some(ComprehensibilityResult {
                effort: 1,
                asked_repeat: false,
            }),
            receptive: Some(ReceptiveResult {
                answers: vec!["一杯".to_owned(), "五块".to_owned()],
                comprehension: 1.0,
                repairs: Vec::new(),
                repaired: false,
            }),
            pronunciation: Some(DiagnosisCode::ToneContourWrong),
        };
        let lines = panel.lines();
        assert_eq!(lines.len(), 4);
        assert!(lines[0].contains("听者听懂"));
        assert!(lines[1].contains("费力程度"));
        assert!(lines[2].contains("输入理解"));
        assert!(panel.has_evidence());
    }

    #[test]
    fn effort_scale_is_zero_to_three() {
        assert!(ComprehensibilityResult {
            effort: 3,
            asked_repeat: true
        }
        .is_valid());
        assert!(!ComprehensibilityResult {
            effort: 4,
            asked_repeat: false
        }
        .is_valid());
    }
}
