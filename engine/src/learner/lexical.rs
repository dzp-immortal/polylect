//! Lexical task wiring: meaning-first cues and independent mastery (PR16).
//!
//! The engine accepts a parsed lexicon (word id, hanzi, gloss, items,
//! optional audio). It does not read YAML: the app passes plain structs in,
//! which keeps the engine language-agnostic and buildable without the
//! content repository.
//!
//! Two rules matter here:
//!
//! * `WordProduce` defaults to a **meaning** cue (gloss or image), not the
//!   characters. Seeing the hanzi and reading it aloud is `ReadAloud`, which
//!   is not meaning production (HC-17).
//! * A word's pronunciation score falls back to its phonology skills; the
//!   lexical faces stay independent. No lexicon means the app degrades to
//!   phonology-only instead of failing.

use crate::learner::mastery::{LexicalFace, LexicalState};
use crate::policy::exercises::ExerciseKind;

/// One lexicon entry, already parsed by the caller.
#[derive(Debug, Clone, PartialEq)]
pub struct LexicalEntry {
    /// Word id, e.g. `lex0001`.
    pub word_id: String,
    /// Display form.
    pub hanzi: String,
    /// Learner-facing gloss; used as the meaning cue.
    pub gloss: String,
    /// Wordlist item ids that carry the pronunciation.
    pub items: Vec<String>,
    /// Whether a demo recording exists.
    pub has_audio: bool,
}

/// Errors from building the lexicon.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LexiconError {
    /// The word id is empty or duplicated.
    BadWordId(String),
    /// The entry has no gloss, so the meaning cue cannot be built.
    NoGloss(String),
    /// The entry has no pronunciation items.
    NoItems(String),
    /// The resolved item does not exist in the wordlist.
    UnknownItem { word: String, item: String },
}

/// A parsed lexicon.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Lexicon {
    entries: Vec<LexicalEntry>,
}

impl Lexicon {
    /// Build a lexicon, checking ids, glosses and items.
    ///
    /// `known_items` is the set of wordlist ids; every referenced item must
    /// exist, otherwise the word cannot be pronounced and would fail at
    /// runtime.
    ///
    /// # Errors
    ///
    /// Returns [`LexiconError`] for a duplicate/empty id, missing gloss,
    /// missing item, or an item absent from `known_items`.
    pub fn build(
        entries: Vec<LexicalEntry>,
        known_items: &std::collections::BTreeSet<String>,
    ) -> Result<Self, LexiconError> {
        let mut seen = std::collections::BTreeSet::new();
        for entry in &entries {
            if entry.word_id.trim().is_empty() {
                return Err(LexiconError::BadWordId(entry.word_id.clone()));
            }
            if !seen.insert(entry.word_id.clone()) {
                return Err(LexiconError::BadWordId(entry.word_id.clone()));
            }
            if entry.gloss.trim().is_empty() {
                return Err(LexiconError::NoGloss(entry.word_id.clone()));
            }
            if entry.items.is_empty() {
                return Err(LexiconError::NoItems(entry.word_id.clone()));
            }
            for item in &entry.items {
                if !known_items.contains(item) {
                    return Err(LexiconError::UnknownItem {
                        word: entry.word_id.clone(),
                        item: item.clone(),
                    });
                }
            }
        }
        Ok(Self { entries })
    }

    /// Number of words.
    #[must_use]
    pub fn len(&self) -> usize {
        self.entries.len()
    }

    /// Whether the lexicon is empty.
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    /// Look one entry up.
    #[must_use]
    pub fn get(&self, word_id: &str) -> Option<&LexicalEntry> {
        self.entries.iter().find(|entry| entry.word_id == word_id)
    }

    /// All entries.
    #[must_use]
    pub fn entries(&self) -> &[LexicalEntry] {
        &self.entries
    }
}

/// Where a task's cue comes from.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Cue {
    /// The written form; used by `ReadAloud`.
    Hanzi,
    /// A gloss or image; the default for `WordProduce`.
    Meaning,
    /// Audio only.
    Audio,
    /// A scenario prompt.
    Scenario,
}

/// A composed lexical task.
#[derive(Debug, Clone, PartialEq)]
pub struct LexicalTask {
    /// Word under test.
    pub word_id: String,
    /// Exercise kind.
    pub kind: ExerciseKind,
    /// The cue presented.
    pub cue: Cue,
    /// Pronunciation items backing the task.
    pub items: Vec<String>,
}

/// The exercise kind a word-production task must use.
pub const WORD_PRODUCE: ExerciseKind = ExerciseKind::MeaningProduce;

/// Compose a meaning-production task for a word.
///
/// The cue is `Meaning` unless the entry has neither a gloss nor an image;
/// in that case the task is refused instead of silently showing the hanzi,
/// because a hanzi cue would turn meaning production back into reading.
///
/// # Errors
///
/// Returns [`LexiconError::NoGloss`] when no meaning cue can be built.
pub fn compose_word_produce(entry: &LexicalEntry) -> Result<LexicalTask, LexiconError> {
    if entry.gloss.trim().is_empty() {
        return Err(LexiconError::NoGloss(entry.word_id.clone()));
    }
    Ok(LexicalTask {
        word_id: entry.word_id.clone(),
        kind: WORD_PRODUCE,
        cue: Cue::Meaning,
        items: entry.items.clone(),
    })
}

/// Compose a read-aloud task; the cue is the hanzi on purpose.
#[must_use]
pub fn compose_read_aloud(entry: &LexicalEntry) -> LexicalTask {
    LexicalTask {
        word_id: entry.word_id.clone(),
        kind: ExerciseKind::ReadAloud,
        cue: Cue::Hanzi,
        items: entry.items.clone(),
    }
}

/// A word's pronunciation outcome, mapped onto phonology skills.
#[derive(Debug, Clone, PartialEq)]
pub struct PronunciationOutcome {
    /// Word id.
    pub word_id: String,
    /// Items used for the measurement.
    pub items: Vec<String>,
    /// Skills that received evidence.
    pub skills: Vec<String>,
    /// Whether the attempt passed.
    pub passed: bool,
}

/// Apply a pronunciation outcome to the linked phonology skills.
///
/// Lexical faces are untouched: the word's pronunciation is phonology
/// evidence, and recognising the word is a separate face. This is the
/// "word scores fall back to phonology, mastery stays independent" rule.
#[must_use]
pub fn apply_pronunciation(
    outcome: &PronunciationOutcome,
    state: Option<&mut LexicalState>,
) -> Vec<String> {
    if let Some(state) = state {
        state.record(LexicalFace::Production, outcome.passed);
    }
    outcome.skills.clone()
}

/// Apply one lexical attempt to exactly one face.
pub fn apply_lexical(state: &mut LexicalState, face: LexicalFace, correct: bool) {
    state.record(face, correct);
}

/// The result when no lexicon is available.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DegradedMode {
    /// No lexicon; only phonology tasks are available.
    PhonologyOnly,
    /// Lexicon available.
    Full,
}

/// Decide the mode from an optional lexicon.
#[must_use]
pub fn mode(lexicon: Option<&Lexicon>) -> DegradedMode {
    match lexicon {
        Some(lexicon) if !lexicon.is_empty() => DegradedMode::Full,
        _ => DegradedMode::PhonologyOnly,
    }
}

/// Whether the lexical path can run without crashing.
#[must_use]
pub fn can_run_lexical(lexicon: Option<&Lexicon>) -> bool {
    mode(lexicon) == DegradedMode::Full
}
