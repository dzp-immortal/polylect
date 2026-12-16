//! Practice session state for the workshop (T25c prep).
//!
//! A session is a small, deterministic state machine on top of the
//! engine: pick an item, show the target, record a take, measure it,
//! refuse when the signal is unusable, diagnose when it is usable, and
//! choose the next item. The engine does all the measuring; this module
//! only sequences it and keeps the learner-facing strings.
//!
//! Recording is behind the [`Recorder`] trait so the state machine is
//! testable without a microphone. The real TUI supplies a cpal-backed
//! recorder; tests supply a scripted one.

use engine::analysis::{
    calibrate_take, dimensions as engine_dimensions, measure as engine_measure,
    quality_gate as engine_gate, Take, Template,
};
use engine::measurement::f0::estimate;
use engine::measurement::normalize::Calibration;
use engine::measurement::refusal::{Refusal, Verdict};
use engine::policy::remediation::{practice_chain, remediation, Retest};
use engine::scoring::diagnose::{aggregate, DiagnosisCode, Dimension};
use engine::scoring::duration::{from_inventory, DurationModel};

// The analysis types live in the engine so the TUI and Android cannot
// drift; these aliases keep the app's existing names.
pub use engine::analysis::{MeasureError, Measurement, Thresholds};

use crate::flow::{intervention_name, retest_next_action, Confidence};
use crate::geometry::Curve;

/// One practice item, loaded from `app-tui/data/content.tsv`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PracticeItem {
    /// Word id, e.g. `w0003`.
    pub id: String,
    /// Traditional hanzi, as the content ships it.
    pub hanzi: String,
    /// Wu romanisation.
    pub roman: String,
    /// Chinese gloss.
    pub gloss: String,
    /// Surface tone class.
    pub tone5: String,
    /// Syllable count.
    pub units: usize,
    /// Tone template id.
    pub template: String,
    /// Skills the item exercises.
    pub skills: Vec<String>,
    /// Scenario the item belongs to.
    pub scenario: String,
}

impl PracticeItem {
    /// Parse one TSV line, skipping the header.
    #[must_use]
    pub fn parse_line(line: &str) -> Option<Self> {
        if line.starts_with("id\t") || line.trim().is_empty() {
            return None;
        }
        let columns: Vec<&str> = line.split('\t').collect();
        if columns.len() != 9 {
            return None;
        }
        Some(Self {
            id: columns[0].to_owned(),
            hanzi: columns[1].to_owned(),
            roman: columns[2].to_owned(),
            gloss: columns[3].to_owned(),
            tone5: columns[4].to_owned(),
            units: columns[5].parse().ok()?,
            template: columns[6].to_owned(),
            skills: columns[7]
                .split(',')
                .filter(|skill| !skill.is_empty())
                .map(str::to_owned)
                .collect(),
            scenario: columns[8].to_owned(),
        })
    }

    /// All items in a scenario.
    #[must_use]
    pub fn in_scenario(items: &[Self], scenario: &str) -> Vec<Self> {
        items
            .iter()
            .filter(|item| item.scenario == scenario)
            .cloned()
            .collect()
    }
}

/// One tone template.
#[derive(Debug, Clone, PartialEq)]
pub struct ToneTemplate {
    /// Template id.
    pub id: String,
    /// Syllable count.
    pub units: usize,
    /// Median curve in semitones, `2 * units`.
    pub median: Vec<f64>,
}

impl ToneTemplate {
    /// Parse a template TSV line.
    #[must_use]
    pub fn parse_line(line: &str) -> Option<Self> {
        let columns: Vec<&str> = line.split('\t').collect();
        if columns.len() != 3 {
            return None;
        }
        let median: Vec<f64> = columns[2]
            .split(',')
            .map(str::parse::<f64>)
            .collect::<Result<_, _>>()
            .ok()?;
        Some(Self {
            id: columns[0].to_owned(),
            units: columns[1].parse().ok()?,
            median,
        })
    }

    /// Look one up by id.
    #[must_use]
    pub fn find<'a>(templates: &'a [Self], id: &str) -> Option<&'a Self> {
        templates.iter().find(|template| template.id == id)
    }
}

/// A recorder the state machine can call.
pub trait Recorder {
    /// Record for at most `max_seconds` and return mono PCM at the
    /// recorder's own sample rate.
    fn record(&mut self, max_seconds: f64) -> Result<Recording, RecorderError>;
}

/// A finished recording.
#[derive(Debug, Clone, PartialEq)]
pub struct Recording {
    /// Mono PCM in `[-1, 1]`.
    pub samples: Vec<f32>,
    /// Sample rate in Hz.
    pub sample_rate: u32,
}

/// Why recording failed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RecorderError {
    /// Learner-facing reason.
    pub reason: String,
}

/// Signal quality gate before diagnosis.
///
/// Delegates to the engine pipeline so the TUI and Android agree.
#[must_use]
pub fn quality_gate(
    recording: &Recording,
    track: Option<&engine::measurement::f0::PitchTrack>,
    expected_s: f64,
) -> Verdict {
    engine_gate(&take_of(recording), track, expected_s)
}

/// Measure a take against the template.
///
/// # Errors
///
/// Returns [`MeasureError`] when pitch cannot be extracted, the curve is
/// empty or the template does not match the syllable count.
pub fn measure(
    recording: &Recording,
    template: &ToneTemplate,
    model: &DurationModel,
    tone5: &str,
    calibration: Option<&Calibration>,
) -> Result<Measurement, MeasureError> {
    engine_measure(
        &take_of(recording),
        &template_of(template),
        model,
        tone5,
        calibration,
    )
}

/// Turn a measurement into the engine's dimension list.
///
/// The thresholds are the PR22 hypothesis values: contour distance above
/// 2.0 is wrong, register above 2.5 semitones is wrong, duration uses
/// the 1.25/0.70 band. The caller passes them in so a future calibration
/// task can change them without touching this module.
#[must_use]
pub fn dimensions(measurement: &Measurement, thresholds: Thresholds) -> Vec<Dimension> {
    engine_dimensions(measurement, thresholds)
}

fn take_of(recording: &Recording) -> Take {
    Take {
        samples: recording.samples.clone(),
        sample_rate: recording.sample_rate,
    }
}

fn template_of(template: &ToneTemplate) -> Template {
    Template {
        id: template.id.clone(),
        units: template.units,
        median: template.median.clone(),
    }
}

/// The state of one practice session.
#[derive(Debug, Clone, PartialEq)]
pub enum SessionPhase {
    /// Showing the target before recording.
    Ready,
    /// Waiting for the microphone.
    Recording,
    /// A take was refused; show why.
    Refused {
        /// The refusal, if the gate produced one.
        refusal: Option<Refusal>,
        /// Learner-facing line.
        line: String,
    },
    /// A take was diagnosed.
    Diagnosed {
        /// The outcome with feedback and next step.
        outcome: Box<crate::flow::AttemptOutcome>,
        /// The measured curve, for the canvas.
        observed: Vec<f64>,
    },
}

/// One practice session over one scenario.
#[derive(Debug, Clone)]
pub struct Session {
    /// Items in the scenario, in presentation order.
    pub items: Vec<PracticeItem>,
    /// Templates the items reference.
    pub templates: Vec<ToneTemplate>,
    /// Index of the current item.
    pub index: usize,
    /// Phase.
    pub phase: SessionPhase,
    /// Consecutive countable failures on the current item.
    pub streak: u8,
    /// Whether perception itself failed.
    pub perception_failed: bool,
    /// Number of takes this session.
    pub takes: usize,
    /// Duration model for the checked/loose tones.
    pub model: DurationModel,
    /// Thresholds.
    pub thresholds: Thresholds,
    /// Speaker calibration from the first accepted take (PR8).
    pub calibration: Option<Calibration>,
}

/// Build the default duration model: checked tones 0.5, loose 1.0.
///
/// # Panics
///
/// Panics if the hard-coded model is rejected by the engine; that would
/// be a contract break caught by the tests.
#[must_use]
pub fn default_duration_model() -> DurationModel {
    let tones = [
        "YinPing",
        "YinQu",
        "YangQu",
        "YinRu",
        "YangRu",
        "YinShang",
        "YangPing",
        "YangShang",
    ];
    let mut per_tone = std::collections::BTreeMap::new();
    for tone in tones {
        let checked = matches!(tone, "YinRu" | "YangRu");
        per_tone.insert(tone.to_owned(), if checked { 0.5 } else { 1.0 });
    }
    let checked = vec!["YinRu".to_owned(), "YangRu".to_owned()];
    from_inventory(&per_tone, &checked).expect("default duration model")
}

impl Session {
    /// Start a session on the first item of a scenario.
    #[must_use]
    pub fn start(
        items: Vec<PracticeItem>,
        templates: Vec<ToneTemplate>,
        thresholds: Thresholds,
    ) -> Self {
        let index = 0;
        Self {
            items,
            templates,
            index,
            phase: SessionPhase::Ready,
            streak: 0,
            perception_failed: false,
            takes: 0,
            model: default_duration_model(),
            thresholds,
            calibration: None,
        }
    }

    /// The current item, if any.
    #[must_use]
    pub fn current(&self) -> Option<&PracticeItem> {
        self.items.get(self.index)
    }

    /// The template for the current item.
    #[must_use]
    pub fn current_template(&self) -> Option<&ToneTemplate> {
        let item = self.current()?;
        ToneTemplate::find(&self.templates, &item.template)
    }

    /// Expected duration for the current item, in seconds.
    #[must_use]
    pub fn expected_seconds(&self) -> f64 {
        self.current()
            .and_then(|item| self.model.expected(&item.tone5).ok())
            .map_or(0.42, |seconds| seconds.max(0.42))
    }

    /// The target curve for the canvas.
    #[must_use]
    pub fn target_curve(&self) -> Curve {
        match self.current_template() {
            Some(template) => Curve::from_semitones(
                &template
                    .median
                    .iter()
                    .map(|value| Some(*value))
                    .collect::<Vec<_>>(),
                1.0,
            ),
            None => Curve::from_semitones(&[], 1.0),
        }
    }

    /// Advance to the next item.
    pub fn advance(&mut self) {
        if self.items.is_empty() {
            return;
        }
        self.index = (self.index + 1) % self.items.len();
        self.phase = SessionPhase::Ready;
        self.streak = 0;
        self.perception_failed = false;
    }

    /// Move to the previous item, wrapping at the first item.
    pub fn previous(&mut self) {
        if self.items.is_empty() {
            return;
        }
        self.index = (self.index + self.items.len() - 1) % self.items.len();
        self.phase = SessionPhase::Ready;
        self.streak = 0;
        self.perception_failed = false;
    }

    /// Run one take through the gate and diagnosis.
    ///
    /// # Errors
    ///
    /// Returns [`MeasureError`] when the signal cannot be measured; in
    /// that case the phase stays ready so the learner can retry.
    pub fn submit(
        &mut self,
        recording: &Recording,
        confidence: Confidence,
    ) -> Result<(), MeasureError> {
        let item = self.current().cloned().ok_or(MeasureError::NoPitch)?;
        let template = self
            .current_template()
            .cloned()
            .ok_or_else(|| MeasureError::BadTemplate(item.template.clone()))?;
        self.takes += 1;
        let expected = self.expected_seconds();
        let track = estimate(&recording.samples, recording.sample_rate)
            .ok()
            .flatten();
        match quality_gate(recording, track.as_ref(), expected) {
            Verdict::Refused(refusal) => {
                self.phase = SessionPhase::Refused {
                    refusal: Some(refusal),
                    line: format!(
                        "{}：{}",
                        refusal.reason.label(),
                        refusal.reason.suggestion()
                    ),
                };
                return Ok(());
            }
            Verdict::Evaluable => {}
        }
        if self.calibration.is_none() {
            self.calibration = calibrate_take(&take_of(recording)).ok();
        }
        let measurement = measure(
            recording,
            &template,
            &self.model,
            &item.tone5,
            self.calibration.as_ref(),
        )?;
        let dims = dimensions(&measurement, self.thresholds);
        let aggregate = aggregate(&dims);
        let outcome = crate::flow::run_attempt(
            &aggregate,
            &measurement.points,
            confidence,
            self.streak,
            self.perception_failed,
        );
        if probe_is_failure(&aggregate) {
            self.streak = self.streak.saturating_add(1);
        } else {
            self.streak = 0;
        }
        if probe_needs_perception(&aggregate) {
            self.perception_failed = true;
        }
        self.phase = SessionPhase::Diagnosed {
            outcome: Box::new(outcome),
            observed: measurement.observed,
        };
        Ok(())
    }

    /// The practice chain for the current diagnosis.
    #[must_use]
    pub fn practice_chain(&self) -> Vec<String> {
        match &self.phase {
            SessionPhase::Diagnosed { outcome, .. } => {
                let plan = remediation(outcome.verdict.primary);
                let chain = practice_chain(outcome.verdict.primary);
                let mut out = vec![format!(
                    "{}：{}",
                    intervention_name(plan.intervention),
                    retest_next_action(plan.retest)
                )];
                for step in chain {
                    out.push(format!(
                        "{}（{}）：{}",
                        step.exercise, step.carrier, step.success
                    ));
                }
                out
            }
            _ => Vec::new(),
        }
    }

    /// The outcome of the last diagnosis, if any.
    #[must_use]
    pub fn last_outcome(&self) -> Option<&crate::flow::AttemptOutcome> {
        match &self.phase {
            SessionPhase::Diagnosed { outcome, .. } => Some(outcome),
            _ => None,
        }
    }

    /// The observed curve of the last take.
    #[must_use]
    pub fn observed(&self) -> Option<&[f64]> {
        match &self.phase {
            SessionPhase::Diagnosed { observed, .. } => Some(observed),
            _ => None,
        }
    }
}

fn probe_is_failure(aggregate: &engine::scoring::diagnose::Aggregate) -> bool {
    aggregate.evaluated
        && aggregate.primary != DiagnosisCode::NotEvaluable
        && aggregate.weakest.is_some()
}

fn probe_needs_perception(aggregate: &engine::scoring::diagnose::Aggregate) -> bool {
    matches!(
        aggregate.primary,
        DiagnosisCode::ToneContourWrong | DiagnosisCode::ToneRegisterWrong
    )
}

/// One line describing the current target.
#[must_use]
pub fn target_line(item: &PracticeItem) -> String {
    format!("{}  {}  {}", item.hanzi, item.roman, item.gloss)
}

/// The intervention for a code, exposed for the renderer.
#[must_use]
pub fn intervention_line(code: DiagnosisCode) -> String {
    let plan = remediation(code);
    format!(
        "{}（示范：{}）",
        intervention_name(plan.intervention),
        plan.demonstration
    )
}

/// The retest line for a code.
#[must_use]
pub fn retest_line(code: DiagnosisCode) -> String {
    let plan = remediation(code);
    match plan.retest {
        Retest::ReadAloud => "换一个词朗读".to_owned(),
        Retest::TwoAfcThenRead => "先听辨二选一，再朗读".to_owned(),
        Retest::None => "调整环境后重录".to_owned(),
    }
}

/// Whether an outcome is countable as a failure.
#[must_use]
pub fn is_failure(outcome: &crate::flow::AttemptOutcome) -> bool {
    outcome.verdict.countable && outcome.verdict.primary != DiagnosisCode::NotEvaluable
}

/// Whether the ladder should drop to perception.
#[must_use]
pub fn should_drop_to_perception(outcome: &crate::flow::AttemptOutcome) -> bool {
    outcome.rung == engine::policy::exercises::LadderRung::Perceive
}

/// Re-export the intervention table for callers that show it.
pub use engine::policy::remediation::Intervention as InterventionKind;

/// Helpers to build a session from parsed TSV text.
#[must_use]
pub fn parse_content(text: &str) -> Vec<PracticeItem> {
    text.lines().filter_map(PracticeItem::parse_line).collect()
}

/// Parse template TSV text.
#[must_use]
pub fn parse_templates(text: &str) -> Vec<ToneTemplate> {
    text.lines().filter_map(ToneTemplate::parse_line).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn session_target_line_is_the_shipped_word() {
        let item = PracticeItem {
            id: "w0003".to_owned(),
            hanzi: "茶".to_owned(),
            roman: "zo".to_owned(),
            gloss: "茶".to_owned(),
            tone5: "YangQu".to_owned(),
            units: 1,
            template: "YangQu-1".to_owned(),
            skills: vec!["tone:YangQu:single".to_owned()],
            scenario: "sc0001".to_owned(),
        };
        assert_eq!(target_line(&item), "茶  zo  茶");
    }

    #[test]
    fn default_model_has_checked_and_loose_tones() {
        let model = default_duration_model();
        assert!((model.expected("YinRu").unwrap_or_default() - 0.5).abs() < 1e-9);
        assert!((model.expected("YinPing").unwrap_or_default() - 1.0).abs() < 1e-9);
    }
}
