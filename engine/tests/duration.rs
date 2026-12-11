//! Duration model tests (PR14, D20).
//!
//! Eight tone keys, checked tones inside 0.40–0.60, loose tones at 1.0,
//! and `DurationWrong` driven by the model's own ratio.

use std::collections::BTreeMap;

use engine::scoring::{
    from_inventory, DurationError, DurationModel, DURATION_TOLERANCE, ENTERING_MAX_RATIO,
    ENTERING_MIN_RATIO, LOOSE_DURATION, TONE_COUNT,
};

fn tones() -> BTreeMap<String, f64> {
    let mut map = BTreeMap::new();
    for tone in [
        "YinPing",
        "YangPing",
        "YinShang",
        "YangShang",
        "YinQu",
        "YangQu",
        "YinRu",
        "YangRu",
    ] {
        map.insert(tone.to_owned(), 1.0);
    }
    map.insert("YinRu".to_owned(), 0.5);
    map.insert("YangRu".to_owned(), 0.5);
    map
}

fn checked() -> Vec<String> {
    vec!["YinRu".to_owned(), "YangRu".to_owned()]
}

#[test]
fn duration_model_has_eight_tones() {
    let model = DurationModel::new(&tones(), &checked()).expect("model");
    assert_eq!(model.per_tone().len(), TONE_COUNT);
    assert_eq!(model.checked().len(), 2);
    assert!(model.is_checked("YinRu"));
    assert!(!model.is_checked("YinPing"));
}

#[test]
fn duration_entering_ratio_is_between_40_and_60_percent() {
    let model = DurationModel::new(&tones(), &checked()).expect("model");
    for tone in model.checked() {
        let value = model.expected(tone).expect("value");
        assert!(
            (ENTERING_MIN_RATIO..=ENTERING_MAX_RATIO).contains(&value),
            "{tone} = {value}"
        );
    }
    assert!((ENTERING_MIN_RATIO - 0.40).abs() < f64::EPSILON);
    assert!((ENTERING_MAX_RATIO - 0.60).abs() < f64::EPSILON);
}

#[test]
fn duration_loose_tones_are_the_reference() {
    let model = DurationModel::new(&tones(), &checked()).expect("model");
    assert!((model.expected("YinPing").expect("value") - LOOSE_DURATION).abs() < f64::EPSILON);
}

#[test]
fn duration_rejects_entering_out_of_band() {
    let mut map = tones();
    map.insert("YinRu".to_owned(), 0.3);
    let error = DurationModel::new(&map, &checked()).expect_err("out of band");
    matches!(error, DurationError::EnteringOutOfBand { .. });
    let mut too_long = tones();
    too_long.insert("YangRu".to_owned(), 0.8);
    assert!(DurationModel::new(&too_long, &checked()).is_err());
}

#[test]
fn duration_rejects_a_loose_tone_off_reference() {
    let mut map = tones();
    map.insert("YinPing".to_owned(), 0.9);
    let error = DurationModel::new(&map, &checked()).expect_err("loose");
    assert!(matches!(error, DurationError::LooseNotReference { .. }));
}

#[test]
fn duration_rejects_a_missing_tone() {
    let mut map = tones();
    map.remove("YangShang");
    assert!(DurationModel::new(&map, &checked()).is_err());
}

#[test]
fn duration_rejects_an_unknown_checked_tone() {
    let mut wrong = checked();
    wrong.push("NotATone".to_owned());
    let error = DurationModel::new(&tones(), &wrong).expect_err("unknown");
    assert!(matches!(error, DurationError::UnknownTone(_)));
}

#[test]
fn duration_classify_flags_duration_wrong_only_outside_the_band() {
    let model = DurationModel::new(&tones(), &checked()).expect("model");
    let on_target = model.classify("YinPing", 1.2).expect("classify");
    assert!(!on_target.is_duration_wrong());
    let stretched = model.classify("YinPing", 3.0).expect("classify");
    assert!(stretched.is_duration_wrong());
    let short = model.classify("YinPing", 0.3).expect("classify");
    assert!(short.is_duration_wrong());
    assert!((DURATION_TOLERANCE - 2.5).abs() < f64::EPSILON);
}

#[test]
fn duration_entering_too_long_is_wrong_against_its_own_model() {
    let model = DurationModel::new(&tones(), &checked()).expect("model");
    // An entering tone read as a full loose syllable is 2x its expected
    // 0.5, still inside 2.5x; read as 1.5x loose it is 3x and wrong.
    let loose_reading = model.classify("YinRu", 1.0).expect("classify");
    assert!(
        !loose_reading.is_duration_wrong(),
        "ratio {}",
        loose_reading.ratio
    );
    let dragged = model.classify("YinRu", 1.5).expect("classify");
    assert!(dragged.is_duration_wrong(), "ratio {}", dragged.ratio);
}

#[test]
fn duration_from_inventory_builds_the_model() {
    let model = from_inventory(&tones(), &checked()).expect("model");
    assert_eq!(model.per_tone().len(), 8);
    assert!(model.classify("YangRu", 0.5).expect("classify").ratio > 0.99);
}
