//! Learner state: mastery, lexical faces and attempts.

pub mod lexical;
pub mod mastery;

pub use lexical::{
    apply_lexical, apply_pronunciation, can_run_lexical, compose_read_aloud, compose_word_produce,
    mode, Cue, DegradedMode, LexicalEntry, LexicalTask, Lexicon, LexiconError,
    PronunciationOutcome, WORD_PRODUCE,
};
pub use mastery::{
    consistency, fit, may_graduate, sensitivity, skill_mastery, LexicalFace, LexicalState, Mastery,
    MasteryBasis, MasteryParts, SensitivityPoint, TemplateTrust, ToleranceSource, GRADUATION_FLOOR,
    MIN_TEMPLATE_SPEAKERS, WEIGHT_CONSISTENCY, WEIGHT_FIT, WEIGHT_FLUENCY, WEIGHT_RETENTION,
};
