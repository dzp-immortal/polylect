//! Meaning-first production tests (PR3, HC-17).

use engine::policy::{
    audit, image_task, meaning_task, read_aloud_task, scheduler_cue_strength, CueType,
    ProductionTask, QuotaAudit, ReceptiveEvidence, RepairEvidence, TaskPurpose,
    MEANING_PRODUCE_QUOTA,
};

#[test]
fn meaning_produce_counts_meaning_and_image_cues() {
    let meaning = meaning_task("t1", TaskPurpose::Instruction);
    assert!(meaning.counts_toward_meaning_quota());
    let image = image_task("t2", TaskPurpose::Transfer);
    assert!(image.counts_toward_meaning_quota());
}

#[test]
fn meaning_produce_excludes_read_aloud() {
    let reading = read_aloud_task("t1", TaskPurpose::Instruction);
    assert!(reading.is_production());
    assert!(!reading.counts_toward_meaning_quota());
}

#[test]
fn meaning_produce_excludes_audio_repeat_and_frames() {
    let repeat = ProductionTask {
        id: "t1".to_owned(),
        kind: engine::policy::ExerciseKind::AudioRepeat,
        cue: CueType::Audio,
        purpose: TaskPurpose::Instruction,
        latency_ms: None,
    };
    assert!(!repeat.counts_toward_meaning_quota());
}

#[test]
fn meaning_produce_quota_is_thirty_percent() {
    let tasks = vec![
        meaning_task("m1", TaskPurpose::Instruction),
        read_aloud_task("r1", TaskPurpose::Instruction),
        read_aloud_task("r2", TaskPurpose::Review),
        read_aloud_task("r3", TaskPurpose::Transfer),
        read_aloud_task("r4", TaskPurpose::Review),
        read_aloud_task("r5", TaskPurpose::Review),
    ];
    let report = audit(&tasks);
    assert_eq!(report.production, 6);
    assert_eq!(report.meaning, 1);
    assert!(report.share < MEANING_PRODUCE_QUOTA);
    assert!(!report.passes());
}

#[test]
fn meaning_produce_audit_passes_at_thirty_percent() {
    let tasks = vec![
        meaning_task("m1", TaskPurpose::Instruction),
        read_aloud_task("r1", TaskPurpose::Instruction),
        read_aloud_task("r2", TaskPurpose::Review),
    ];
    let report = audit(&tasks);
    assert!((report.share - 1.0 / 3.0).abs() < 1e-9);
    assert!(report.passes());
}

#[test]
fn meaning_produce_empty_audit_fails() {
    let report: QuotaAudit = audit(&[]);
    assert_eq!(report.production, 0);
    assert!(!report.passes());
}

#[test]
fn meaning_produce_cue_strength_orders_the_cues() {
    let hanzi = read_aloud_task("h", TaskPurpose::Instruction);
    let image = image_task("i", TaskPurpose::Instruction);
    assert!(image.cue_strength() > hanzi.cue_strength());
    assert!((scheduler_cue_strength(&hanzi) - 0.2).abs() < f64::EPSILON);
    assert!(image.cue_strength() <= 1.0);
}

#[test]
fn meaning_produce_records_latency() {
    let mut task = meaning_task("m1", TaskPurpose::Review);
    assert!(task.latency_ms.is_none());
    task.record_latency(850);
    assert_eq!(task.latency_ms, Some(850));
}

#[test]
fn meaning_produce_receptive_evidence_is_its_own_thing() {
    assert!(ReceptiveEvidence::is_receptive());
    let evidence = ReceptiveEvidence {
        correct: true,
        latency_ms: 4200,
        requested_replay: false,
    };
    assert!(evidence.correct);
}

#[test]
fn meaning_produce_repair_needs_no_asr() {
    assert!(!RepairEvidence::needs_asr());
    let evidence = RepairEvidence {
        understood: true,
        strategy: "request_repeat".to_owned(),
        repaired: true,
    };
    assert!(evidence.is_success());
}
