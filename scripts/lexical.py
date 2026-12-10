"""Word-level verdicts fall back to phonology (P15).

PS8 / D50 pins the contract:

* a word exercise is ``WordProduce`` or ``WordRecognize``; ``WordProduce``
  defaults to a *meaning* cue;
* the attempt still uses the seven-value closed diagnosis enum (HC-1);
  word-level evidence does not add a diagnosis variant;
* lexeme mastery (``form_meaning / meaning_form / production``) is kept
  separately from phonology skill state;
* a correct word adds +0.5 evidence to each linked phonology skill; a
  wrong word only updates the lexeme and never pollutes unrelated skills;
* ``LexicalSkillLink`` is a serialisable declarative table, not a
  function pointer (HC-20 / D50).

This module is the Python reference the engine will mirror; it holds no
runtime state of its own.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

DIAGNOSIS_CODES: tuple[str, ...] = (
    "ToneContourWrong",
    "ToneRegisterWrong",
    "ToneTimingWrong",
    "EnteringMissing",
    "DurationWrong",
    "VoicingWrong",
    "NotEvaluable",
)
WORD_EXERCISES: tuple[str, ...] = ("WordProduce", "WordRecognize")
RELATIONS: frozenset[str] = frozenset({"carrier", "minimal_pair", "context"})
DEFAULT_CUE = {"WordProduce": "Meaning", "WordRecognize": "Hanzi"}
LEXEME_COMPONENTS = {
    "WordProduce": "production",
    "WordRecognize": "form_meaning",
}
CORRECT_EVIDENCE = 0.5
EVIDENCE_CAP = 1.0


class LexicalError(ValueError):
    """Raised when a word attempt or link table violates PS8."""


@dataclass(frozen=True)
class WordAttempt:
    """One immutable word-level attempt.

    ``verdict`` is always one of the seven closed diagnosis values. A
    correct attempt carries no diagnosis; the field exists so the closed
    enum is visible at the type boundary.
    """

    word: str
    exercise: str
    correct: bool
    cue: str | None = None
    verdict: str = "NotEvaluable"

    def __post_init__(self) -> None:
        if self.exercise not in WORD_EXERCISES:
            raise LexicalError(
                f"unknown word exercise {self.exercise!r}; allowed: {', '.join(WORD_EXERCISES)}"
            )
        if self.verdict not in DIAGNOSIS_CODES:
            raise LexicalError(f"verdict {self.verdict!r} is outside the closed seven-value enum")
        if self.cue is None:
            object.__setattr__(self, "cue", DEFAULT_CUE[self.exercise])

    @property
    def target(self) -> str:
        return self.word

    @property
    def diagnosis(self) -> str | None:
        return None if self.correct else self.verdict


@dataclass
class SkillState:
    """Minimal phonology skill state touched by a word attempt."""

    evidence: float = 0.0
    attempts: int = 0


@dataclass
class LexicalState:
    """Independent lexeme mastery; never copied from skill state."""

    form_meaning: float = 0.0
    meaning_form: float = 0.0
    production: float = 0.0
    attempts: int = 0


@dataclass(frozen=True)
class SkillUpdate:
    """One evidence increment handed to a phonology skill cell."""

    skill_id: str
    delta: float
    word: str


@dataclass
class SkillUpdateLog:
    """Accumulates updates for callers that want an audit trail."""

    updates: list[SkillUpdate] = field(default_factory=list)


def serialise_links(links: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    """Return a plain-JSON form of the link table.

    Rejects non-numeric weights and unknown relations so a function
    pointer (or a stringified lambda) can never be persisted (HC-20).
    """
    payload: dict[str, Any] = {"schema_version": 1, "links": []}
    out: list[dict[str, Any]] = payload["links"]
    for word_id in sorted(links):
        for link in links[word_id]:
            relation = link.get("relation")
            if relation not in RELATIONS:
                raise LexicalError(f"{word_id}: unknown relation {relation!r}")
            weight = link.get("weight")
            if not isinstance(weight, int | float) or isinstance(weight, bool):
                raise LexicalError(f"{word_id}: weight {weight!r} is not a number")
            if not 0.0 <= float(weight) <= 1.0:
                raise LexicalError(f"{word_id}: weight {weight} outside 0..1")
            if not isinstance(link.get("skill_id"), str):
                raise LexicalError(f"{word_id}: skill_id must be a string")
            out.append(
                {
                    "word_id": str(link.get("word_id", word_id)),
                    "skill_id": str(link["skill_id"]),
                    "relation": str(relation),
                    "weight": float(weight),
                    "source": str(link.get("source", "")),
                }
            )
    return payload


def load_links(document: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Index a links document by word id, validating each row."""
    serialise_links(
        {
            str(link.get("word_id", "")): [link]
            for link in document.get("links", [])
        }
    )
    links: dict[str, list[dict[str, Any]]] = {}
    for link in document.get("links", []):
        links.setdefault(str(link.get("word_id")), []).append(dict(link))
    return links


def _lexeme(state: LexicalState, attempt: WordAttempt) -> float:
    component = LEXEME_COMPONENTS[attempt.exercise]
    setattr(state, component, 1.0 if attempt.correct else 0.0)
    state.attempts += 1
    return float(getattr(state, component))


def apply_attempt(
    attempt: WordAttempt,
    skills: dict[str, SkillState],
    lexemes: dict[str, LexicalState],
    links: Mapping[str, Sequence[Mapping[str, Any]]],
    log: SkillUpdateLog | None = None,
) -> list[SkillUpdate]:
    """Record one word attempt; returns the phonology updates it caused.

    The lexeme is always updated (that is the item queue). Only a correct
    attempt propagates evidence to the linked phonology cells, and only
    for the word's own links (D50: wrong word must not pollute unrelated
    skills).
    """
    lexeme = lexemes.setdefault(attempt.word, LexicalState())
    _lexeme(lexeme, attempt)
    updates: list[SkillUpdate] = []
    if not attempt.correct:
        return updates
    for link in links.get(attempt.word, []):
        skill_id = str(link["skill_id"])
        weight = float(link["weight"])
        delta = CORRECT_EVIDENCE * weight
        state = skills.setdefault(skill_id, SkillState())
        before = state.evidence
        state.evidence = min(EVIDENCE_CAP, state.evidence + delta)
        state.attempts += 1
        actual = state.evidence - before
        if actual > 0.0:
            updates.append(SkillUpdate(skill_id=skill_id, delta=actual, word=attempt.word))
    if log is not None:
        log.updates.extend(updates)
    return updates
