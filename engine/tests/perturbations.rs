//! Perturbation tests (PR22, D69).
//!
//! Four labelled kinds: the three synthetic ones are produced from a
//! known whistle, the splice is only present with real audio and is
//! otherwise labelled `missing`. No sample is faked.

use engine::measurement::perturbation::Perturbation;
use engine::measurement::perturbation::{
    build_set, de_check, f0_resynthesis, splice, time_stretch, validate_set, Availability,
    Dimension, PerturbationKind, SyllableRecording,
};
use engine::scoring::DiagnosisCode;

const CURVE: [f64; 4] = [6.0, 6.0, -3.0, -6.0];

fn base_set() -> Vec<Perturbation> {
    build_set("tone:YinPing:single", &CURVE, 2, 16_000, 200.0, None).expect("set")
}

#[test]
fn perturbations_cover_four_kinds() {
    let set = base_set();
    let kinds: std::collections::BTreeSet<_> = set.iter().map(|sample| sample.label.kind).collect();
    assert_eq!(kinds.len(), 4, "four distinct operations");
    assert!(kinds.contains(&PerturbationKind::Splice));
}

#[test]
fn perturbations_have_exact_labels() {
    let set = base_set();
    for sample in &set {
        let label = &sample.label;
        assert_ne!(label.id, "");
        assert_ne!(label.skill, "");
        assert!(matches!(label.source.as_str(), "synthetic" | "real"));
        assert!(validate_set(&set).is_ok());
    }
    let register = set
        .iter()
        .find(|sample| sample.label.dimension == Dimension::Register)
        .expect("register perturbation");
    assert_eq!(register.label.expected, DiagnosisCode::ToneRegisterWrong);
    let entering = set
        .iter()
        .find(|sample| sample.label.kind == PerturbationKind::DeCheck)
        .expect("de-check");
    assert_eq!(entering.label.expected, DiagnosisCode::EnteringMissing);
}

#[test]
fn perturbations_splice_is_missing_without_real_audio() {
    let set = base_set();
    let splice_sample = set
        .iter()
        .find(|sample| sample.label.kind == PerturbationKind::Splice)
        .expect("splice slot");
    assert_eq!(splice_sample.availability, Availability::Missing);
    assert_eq!(splice_sample.samples, Vec::<f32>::new());
    assert!(splice_sample.seconds.abs() < f64::EPSILON);
}

#[test]
fn perturbations_splice_requires_the_same_speaker() {
    let samples = vec![0.1_f32; 1000];
    let replacement = SyllableRecording {
        speaker: "s02".to_owned(),
        samples: vec![0.2_f32; 200],
    };
    assert!(splice(&samples, (300, 500), "s01", &replacement).is_err());
    let same = SyllableRecording {
        speaker: "s01".to_owned(),
        samples: vec![0.2_f32; 200],
    };
    let spliced = splice(&samples, (300, 500), "s01", &same).expect("same speaker");
    assert_eq!(spliced.len(), samples.len());
}

#[test]
fn perturbations_time_stretch_is_1_4x() {
    let samples = vec![0.25_f32; 1000];
    let stretched = time_stretch(&samples, 1.4).expect("stretch");
    assert_eq!(stretched.len(), 1400);
    assert!(time_stretch(&samples, 0.0).is_err());
    assert!(time_stretch(&[], 1.4).is_err());
}

#[test]
fn perturbations_de_check_removes_the_ending() {
    let mut samples = vec![0.5_f32; 2000];
    samples[1990] = 0.9;
    let dechecked = de_check(&samples).expect("de-check");
    assert!(dechecked.len() > samples.len(), "1.5x after dropping 25%");
    assert!(dechecked.last().copied().unwrap_or(1.0) < 0.5);
}

#[test]
fn perturbations_f0_resynthesis_shifts_register() {
    let samples = f0_resynthesis(&CURVE, 2, 16_000, 200.0, 6.0).expect("shift");
    assert_ne!(samples, Vec::<f32>::new());
    assert!(f0_resynthesis(&CURVE, 2, 16_000, 200.0, f64::NAN).is_err());
}

#[test]
fn perturbations_validate_rejects_faked_splice() {
    let mut set = base_set();
    for sample in &mut set {
        if sample.label.kind == PerturbationKind::Splice {
            sample.availability = Availability::Present;
        }
    }
    assert!(validate_set(&set).is_err());
}

#[test]
fn perturbations_all_four_kinds_are_named() {
    let names: Vec<&str> = PerturbationKind::ALL
        .iter()
        .map(|kind| kind.name())
        .collect();
    assert_eq!(
        names,
        vec!["f0_resynthesis", "de_check", "time_stretch", "splice"]
    );
    assert!(PerturbationKind::F0Resynthesis.is_synthetic());
    assert!(!PerturbationKind::Splice.is_synthetic());
}

#[test]
fn perturbations_score_set_has_three_columns() {
    use engine::measurement::perturbation::build_set;
    use engine::scoring::perturbation::{score_set, ScoreThresholds};
    let curve = [6.0_f64, 6.0, -3.0, -6.0];
    let set = build_set("tone:YinPing:single", &curve, 2, 16_000, 200.0, None).expect("set");
    let report = score_set(&set, &curve, 2, 16_000, 200.0, ScoreThresholds::default());
    assert_eq!(report.missing, 1, "the splice is missing");
    assert_eq!(report.samples.len(), 4, "four synthetic samples scored");
    assert_eq!(report.positives, 1);
    assert!(
        report.positive_rate() >= 0.95,
        "clean signal must stay inside every tolerance: {}",
        report.positive_rate()
    );
    assert!(
        report.negative_rate() >= 0.80,
        "each label must move its own dimension: {}",
        report.negative_rate()
    );
    assert!(
        report.localisation_rate() >= 0.90,
        "distance and register must both be measured: {}",
        report.localisation_rate()
    );
    let per_kind = report.per_kind();
    assert_eq!(per_kind.len(), 4);
    assert_eq!(per_kind[3], (PerturbationKind::Splice, 0, 0));
}

#[test]
fn perturbations_register_label_is_measured_against_the_speaker() {
    use engine::measurement::perturbation::build_set;
    use engine::scoring::perturbation::{score_set, ScoreThresholds};
    let curve = [6.0_f64, 6.0, -3.0, -6.0];
    let set = build_set("tone:YinPing:single", &curve, 2, 16_000, 200.0, None).expect("set");
    let report = score_set(&set, &curve, 2, 16_000, 200.0, ScoreThresholds::default());
    let high = report
        .samples
        .iter()
        .find(|sample| sample.id.ends_with("-high"))
        .expect("raised sample");
    assert!(high.is_hit(), "checks {:?}", high.checks);
    assert!(
        high.register.unwrap_or(0.0) > 2.5,
        "register {}",
        high.register.unwrap_or(0.0)
    );
    let stretched = report
        .samples
        .iter()
        .find(|sample| sample.kind == PerturbationKind::TimeStretch)
        .expect("stretch");
    assert!(stretched.is_hit(), "checks {:?}", stretched.checks);
    assert!(stretched.duration_ratio.unwrap_or(0.0) > 1.25);
}
