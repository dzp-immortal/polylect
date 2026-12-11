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

use engine::measurement::f0::{estimate, PitchTrack};
use engine::measurement::normalize::{calibrate, normalise, resample};
use engine::measurement::refusal::{gate, snr_db, Refusal, SignalStats, Verdict};
use engine::policy::remediation::{practice_chain, remediation, Retest};
use engine::scoring::diagnose::{aggregate, DiagnosisCode, Dimension};
use engine::scoring::distance::{dtw_distance, point_diagnosis, PointDiagnosis};
use engine::scoring::duration::{from_inventory, DurationModel};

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

/// Measured evidence for one take.
#[derive(Debug, Clone, PartialEq)]
pub struct Measurement {
    /// Normalised pitch curve, `2 * units`.
    pub observed: Vec<f64>,
    /// DTW distance to the template.
    pub distance: f64,
    /// Per-syllable deviation.
    pub points: Vec<PointDiagnosis>,
    /// Duration verdict when the tone model knows the tone.
    pub duration_wrong: Option<bool>,
    /// Coverage of the pitch track as a share of the take.
    pub voiced_ratio: f64,
}

/// Why a take could not be measured.
#[derive(Debug, Clone, PartialEq)]
pub enum MeasureError {
    /// The engine could not extract pitch.
    NoPitch,
    /// The curve could not be normalised.
    NoVoiced,
    /// The template is missing or malformed.
    BadTemplate(String),
}

/// Signal quality gate before diagnosis.
#[must_use]
pub fn quality_gate(recording: &Recording, track: Option<&PitchTrack>, expected_s: f64) -> Verdict {
    let frame_energies: Vec<f64> = recording
        .samples
        .chunks(480)
        .map(|chunk| {
            let sum: f64 = chunk.iter().map(|sample| f64::from(*sample).powi(2)).sum();
            sum / chunk.len().max(1) as f64
        })
        .collect();
    let snr = snr_db(&frame_energies).unwrap_or(0.0);
    let voiced = track.map_or(0.0, |track| track.voiced_ratio);
    let clipping = {
        let clipped = recording
            .samples
            .iter()
            .filter(|sample| sample.abs() >= 0.999)
            .count();
        clipped as f64 / recording.samples.len().max(1) as f64
    };
    let duration = recording.samples.len() as f64 / f64::from(recording.sample_rate);
    gate(SignalStats {
        snr_db: snr,
        voiced_ratio: voiced,
        clipping_ratio: clipping,
        duration_s: duration,
        expected_s,
    })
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
) -> Result<Measurement, MeasureError> {
    let track = estimate(&recording.samples, recording.sample_rate)
        .ok()
        .flatten()
        .ok_or(MeasureError::NoPitch)?;
    let calibration = calibrate(&track).map_err(|_| MeasureError::NoVoiced)?;
    let normalised = normalise(&track, &calibration).map_err(|_| MeasureError::NoVoiced)?;
    let observed = resample(&normalised, template.units).map_err(|_| MeasureError::NoVoiced)?;
    if observed.len() != template.median.len() {
        return Err(MeasureError::BadTemplate(template.id.clone()));
    }
    let distance = dtw_distance(&observed, &template.median)
        .map_err(|_| MeasureError::BadTemplate(template.id.clone()))?;
    let points = point_diagnosis(&observed, &template.median, template.units)
        .map_err(|_| MeasureError::BadTemplate(template.id.clone()))?;
    let seconds = recording.samples.len() as f64 / f64::from(recording.sample_rate);
    let duration_wrong = model
        .classify(tone5, seconds)
        .ok()
        .map(|verdict| verdict.wrong);
    Ok(Measurement {
        observed,
        distance,
        points,
        duration_wrong,
        voiced_ratio: track.voiced_ratio,
    })
}

/// Turn a measurement into the engine's dimension list.
///
/// The thresholds are the PR22 hypothesis values: contour distance above
/// 2.0 is wrong, register above 2.5 semitones is wrong, duration uses
/// the 1.25/0.70 band. The caller passes them in so a future calibration
/// task can change them without touching this module.
#[must_use]
pub fn dimensions(measurement: &Measurement, thresholds: Thresholds) -> Vec<Dimension> {
    let mean_abs: f64 = measurement
        .points
        .iter()
        .map(|point| point.magnitude)
        .sum::<f64>()
        / measurement.points.len().max(1) as f64;
    let contour_ok = measurement.distance <= thresholds.contour;
    let register_ok = mean_abs <= thresholds.register;
    let mut out = vec![
        Dimension {
            name: "contour",
            score: Some(if contour_ok {
                0.9
            } else {
                (thresholds.contour / measurement.distance.max(1e-9)).min(1.0)
            }),
            diagnosis: DiagnosisCode::ToneContourWrong,
        },
        Dimension {
            name: "register",
            score: Some(if register_ok {
                0.9
            } else {
                (thresholds.register / mean_abs.max(1e-9)).min(1.0)
            }),
            diagnosis: DiagnosisCode::ToneRegisterWrong,
        },
    ];
    out.push(match measurement.duration_wrong {
        Some(true) => Dimension {
            name: "duration",
            score: Some(0.5),
            diagnosis: DiagnosisCode::DurationWrong,
        },
        _ => Dimension {
            name: "duration",
            score: Some(0.95),
            diagnosis: DiagnosisCode::DurationWrong,
        },
    });
    out
}

/// Thresholds used for the local diagnosis (PR22 hypothesis values).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Thresholds {
    /// DTW contour distance above which the contour is wrong.
    pub contour: f64,
    /// Mean absolute deviation in semitones above which the register is wrong.
    pub register: f64,
}

impl Default for Thresholds {
    fn default() -> Self {
        Self {
            contour: 2.0,
            register: 2.5,
        }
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
        let measurement = measure(recording, &template, &self.model, &item.tone5)?;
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
