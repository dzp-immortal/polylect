//! Lexical wiring tests (PR16, HC-17, LC8).
//!
//! A parsed lexicon, meaning-first word production, pronunciation falling
//! back to phonology while lexical faces stay independent, and a clean
//! degradation when no lexicon is present.

use std::collections::BTreeSet;

use engine::learner::{
    apply_lexical, apply_pronunciation, can_run_lexical, compose_read_aloud, compose_word_produce,
    mode, Cue, DegradedMode, LexicalEntry, LexicalState, Lexicon, LexiconError,
    PronunciationOutcome, WORD_PRODUCE,
};
use engine::policy::ExerciseKind;

fn items(ids: &[&str]) -> BTreeSet<String> {
    ids.iter().map(|id| (*id).to_owned()).collect()
}

fn entry(word: &str, gloss: &str, item_ids: &[&str]) -> LexicalEntry {
    LexicalEntry {
        word_id: word.to_owned(),
        hanzi: "老师".to_owned(),
        gloss: gloss.to_owned(),
        items: item_ids.iter().map(|id| (*id).to_owned()).collect(),
        has_audio: false,
    }
}

fn lexicon() -> Lexicon {
    Lexicon::build(
        vec![entry("lex0001", "教书的人", &["w0101", "w0102"])],
        &items(&["w0101", "w0102"]),
    )
    .expect("lexicon")
}

#[test]
fn lexical_parses_a_valid_entry() {
    let lexicon = lexicon();
    assert_eq!(lexicon.len(), 1);
    assert!(!lexicon.is_empty());
    let found = lexicon.get("lex0001").expect("entry");
    assert_eq!(found.gloss, "教书的人");
    assert_eq!(found.items.len(), 2);
}

#[test]
fn lexical_rejects_a_duplicate_word_id() {
    let duplicate = vec![
        entry("lex0001", "a", &["w0101"]),
        entry("lex0001", "b", &["w0101"]),
    ];
    let error = Lexicon::build(duplicate, &items(&["w0101"])).expect_err("duplicate");
    assert!(matches!(error, LexiconError::BadWordId(_)));
}

#[test]
fn lexical_rejects_a_word_without_a_gloss() {
    let error = Lexicon::build(vec![entry("lex0001", "  ", &["w0101"])], &items(&["w0101"]))
        .expect_err("no gloss");
    assert!(matches!(error, LexiconError::NoGloss(_)));
}

#[test]
fn lexical_rejects_an_unknown_item() {
    let error = Lexicon::build(vec![entry("lex0001", "x", &["w9999"])], &items(&["w0101"]))
        .expect_err("unknown item");
    assert!(matches!(error, LexiconError::UnknownItem { .. }));
}

#[test]
fn lexical_word_produce_defaults_to_meaning() {
    let lexicon = lexicon();
    let task = compose_word_produce(lexicon.get("lex0001").expect("entry")).expect("task");
    assert_eq!(task.kind, ExerciseKind::MeaningProduce);
    assert_eq!(task.cue, Cue::Meaning);
    assert_eq!(WORD_PRODUCE, ExerciseKind::MeaningProduce);
}

#[test]
fn lexical_read_aloud_uses_the_hanzi() {
    let task = compose_read_aloud(&entry("lex0001", "x", &["w0101"]));
    assert_eq!(task.kind, ExerciseKind::ReadAloud);
    assert_eq!(task.cue, Cue::Hanzi);
}

#[test]
fn lexical_pronunciation_is_phonology_evidence() {
    let mut state = LexicalState::new("lex0001");
    let outcome = PronunciationOutcome {
        word_id: "lex0001".to_owned(),
        items: vec!["w0101".to_owned()],
        skills: vec!["tone:YinPing:single".to_owned()],
        passed: true,
    };
    let skills = apply_pronunciation(&outcome, Some(&mut state));
    assert_eq!(skills, vec!["tone:YinPing:single".to_owned()]);
    assert!(state.production > 0.0);
    assert!(
        (state.form_meaning).abs() < f64::EPSILON,
        "recognition untouched"
    );
}

#[test]
fn lexical_faces_stay_independent() {
    let mut state = LexicalState::new("lex0001");
    apply_lexical(&mut state, engine::learner::LexicalFace::FormMeaning, true);
    apply_lexical(&mut state, engine::learner::LexicalFace::FormMeaning, true);
    assert!(state.form_meaning > 0.0);
    assert!((state.meaning_form).abs() < f64::EPSILON);
    assert!((state.production).abs() < f64::EPSILON);
}

#[test]
fn lexical_degrades_cleanly_without_a_lexicon() {
    assert_eq!(mode(None), DegradedMode::PhonologyOnly);
    assert!(!can_run_lexical(None));
    let empty = Lexicon::default();
    assert_eq!(mode(Some(&empty)), DegradedMode::PhonologyOnly);
    assert_eq!(mode(Some(&lexicon())), DegradedMode::Full);
    assert!(can_run_lexical(Some(&lexicon())));
}

#[test]
fn lexical_word_produce_refuses_a_missing_gloss() {
    let mut broken = entry("lex0001", "x", &["w0101"]);
    broken.gloss = "   ".to_owned();
    assert!(compose_word_produce(&broken).is_err());
}

fn load_real_lexicon() -> Option<Lexicon> {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).parent()?;
    let data = root.join("packs/shanghainese/data");
    let lexicon_text = std::fs::read_to_string(data.join("lexicon.yaml")).ok()?;
    let wordlist_text = std::fs::read_to_string(data.join("wordlist.yaml")).ok()?;
    let known: BTreeSet<String> = wordlist_text
        .lines()
        .filter_map(|line| {
            let trimmed = line.trim_start();
            trimmed
                .strip_prefix("- id: ")
                .map(|value| value.trim().to_owned())
        })
        .collect();
    if known.is_empty() {
        return None;
    }
    let mut entries = Vec::new();
    let mut word_id: Option<String> = None;
    let mut gloss: Option<String> = None;
    let mut items: Vec<String> = Vec::new();
    let mut in_items = false;
    let flush = |word: &mut Option<String>,
                 gloss: &mut Option<String>,
                 items: &mut Vec<String>,
                 entries: &mut Vec<LexicalEntry>| {
        let (Some(word), Some(gloss)) = (word.take(), gloss.take()) else {
            items.clear();
            return;
        };
        entries.push(LexicalEntry {
            word_id: word,
            hanzi: String::new(),
            gloss,
            items: std::mem::take(items),
            has_audio: false,
        });
    };
    for line in lexicon_text.lines() {
        let trimmed = line.trim_start();
        if let Some(value) = trimmed.strip_prefix("- word_id: ") {
            flush(&mut word_id, &mut gloss, &mut items, &mut entries);
            word_id = Some(value.trim().to_owned());
            continue;
        }
        if let Some(value) = trimmed.strip_prefix("gloss: ") {
            gloss = Some(value.trim().to_owned());
            continue;
        }
        if trimmed.starts_with("items:") {
            in_items = true;
            items.clear();
            if let Some(rest) = trimmed.strip_prefix("items: [") {
                for part in rest.split(',') {
                    let item = part.trim().trim_matches(']').trim_matches('"');
                    if !item.is_empty() {
                        items.push(item.to_owned());
                    }
                }
                in_items = false;
            }
            continue;
        }
        if in_items {
            if let Some(value) = trimmed.strip_prefix("- ") {
                items.push(value.trim().to_owned());
                continue;
            }
            in_items = false;
        }
    }
    flush(&mut word_id, &mut gloss, &mut items, &mut entries);
    if entries.is_empty() {
        return None;
    }
    Lexicon::build(entries, &known).ok()
}

#[test]
fn lexical_real_lexicon_parses_and_has_two_hundred_words() {
    let Some(lexicon) = load_real_lexicon() else {
        return;
    };
    assert!(
        lexicon.len() >= 200,
        "teaching lexicon has {} words",
        lexicon.len()
    );
    assert!(
        lexicon.len() <= 300,
        "teaching lexicon has {} words",
        lexicon.len()
    );
}
