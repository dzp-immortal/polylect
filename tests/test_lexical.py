"""Tests for word-level verdicts falling back to phonology (P15).

PS8 / D50: a word attempt produces an ordinary `Attempt` whose verdict
is one of the seven closed diagnosis values; a correct word adds evidence
to the linked phonology cells, a wrong word only updates the lexeme and
must not pollute unrelated skills.
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from scripts.lexical import (
    DIAGNOSIS_CODES,
    WORD_EXERCISES,
    LexicalError,
    LexicalState,
    SkillState,
    SkillUpdate,
    WordAttempt,
    apply_attempt,
    load_links,
    serialise_links,
)


def _link(word: str, skill: str, weight: float = 1.0) -> dict[str, Any]:
    return {
        "word_id": word,
        "skill_id": skill,
        "relation": "carrier",
        "weight": weight,
        "source": "scripts/lexicon.py",
    }


class DirectionTest(unittest.TestCase):
    def test_word_produce_defaults_to_a_meaning_cue(self) -> None:
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        self.assertEqual(attempt.cue, "Meaning")

    def test_word_recognize_uses_a_hanzi_cue(self) -> None:
        attempt = WordAttempt(word="lex0001", exercise="WordRecognize", correct=True)
        self.assertEqual(attempt.cue, "Hanzi")

    def test_unknown_exercise_is_rejected(self) -> None:
        with self.assertRaises(LexicalError):
            WordAttempt(word="lex0001", exercise="WordSpell", correct=True)

    def test_exercise_set_is_exactly_two(self) -> None:
        self.assertEqual(WORD_EXERCISES, ("WordProduce", "WordRecognize"))


class VerdictTest(unittest.TestCase):
    def test_verdict_is_one_of_seven_codes(self) -> None:
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        self.assertIn(attempt.verdict, DIAGNOSIS_CODES)

    def test_verdict_has_exactly_seven_values(self) -> None:
        self.assertEqual(len(DIAGNOSIS_CODES), 7)

    def test_no_new_diagnosis_variant(self) -> None:
        self.assertEqual(
            set(DIAGNOSIS_CODES),
            {
                "ToneContourWrong",
                "ToneRegisterWrong",
                "ToneTimingWrong",
                "EnteringMissing",
                "DurationWrong",
                "VoicingWrong",
                "NotEvaluable",
            },
        )

    def test_correct_word_is_not_a_diagnosis(self) -> None:
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        self.assertIsNone(attempt.diagnosis)


class LinkTest(unittest.TestCase):
    def test_serialise_links_is_plain_json(self) -> None:
        links = {"lex0001": [_link("lex0001", "tone:YinPing:single")]}
        payload = serialise_links(links)
        self.assertEqual(json.loads(json.dumps(payload)), payload)

    def test_serialise_rejects_non_numeric_weight(self) -> None:
        links = {"lex0001": [{**_link("lex0001", "tone:YinPing:single"), "weight": "heavy"}]}
        with self.assertRaises(LexicalError):
            serialise_links(links)

    def test_load_links_indexes_by_word(self) -> None:
        document = {
            "links": [
                _link("lex0001", "tone:YinPing:single"),
                _link("lex0001", "tone:YinQu:single"),
                _link("lex0002", "tone:YangQu:single"),
            ]
        }
        links = load_links(document)
        self.assertEqual(
            sorted(links), ["lex0001", "lex0002"]
        )
        self.assertEqual(len(links["lex0001"]), 2)

    def test_load_links_rejects_unknown_relation(self) -> None:
        document = {"links": [{**_link("lex0001", "tone:YinPing:single"), "relation": "hook"}]}
        with self.assertRaises(LexicalError):
            load_links(document)

    def test_load_links_rejects_weights_outside_zero_one(self) -> None:
        document = {"links": [{**_link("lex0001", "tone:YinPing:single"), "weight": 1.5}]}
        with self.assertRaises(LexicalError):
            load_links(document)


class FallbackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.links = {"lex0001": [_link("lex0001", "tone:YinPing:single")]}

    def test_correct_word_updates_linked_skill(self) -> None:
        skills: dict[str, SkillState] = {}
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        updates = apply_attempt(attempt, skills, lexemes, self.links)
        self.assertEqual(len(updates), 1)
        self.assertIsInstance(updates[0], SkillUpdate)
        self.assertEqual(updates[0].skill_id, "tone:YinPing:single")
        self.assertAlmostEqual(skills["tone:YinPing:single"].evidence, 0.5)

    def test_correct_word_updates_lexeme_production(self) -> None:
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        apply_attempt(attempt, {}, lexemes, self.links)
        self.assertAlmostEqual(lexemes["lex0001"].production, 1.0)

    def test_wrong_word_does_not_touch_linked_skill(self) -> None:
        skills: dict[str, SkillState] = {}
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=False)
        updates = apply_attempt(attempt, skills, lexemes, self.links)
        self.assertEqual(updates, [])
        self.assertNotIn("tone:YinPing:single", skills)

    def test_wrong_word_only_updates_the_lexeme(self) -> None:
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=False)
        apply_attempt(attempt, {}, lexemes, self.links)
        self.assertAlmostEqual(lexemes["lex0001"].production, 0.0)
        self.assertEqual(lexemes["lex0001"].attempts, 1)

    def test_wrong_word_does_not_pollute_other_words(self) -> None:
        lexemes: dict[str, LexicalState] = {"lex0002": LexicalState()}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=False)
        apply_attempt(attempt, {}, lexemes, self.links)
        self.assertEqual(lexemes["lex0002"].attempts, 0)

    def test_word_without_links_still_updates_its_lexeme(self) -> None:
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0404", exercise="WordRecognize", correct=True)
        updates = apply_attempt(attempt, {}, lexemes, self.links)
        self.assertEqual(updates, [])
        self.assertAlmostEqual(lexemes["lex0404"].form_meaning, 1.0)

    def test_word_recognize_updates_form_meaning(self) -> None:
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordRecognize", correct=True)
        apply_attempt(attempt, {}, lexemes, self.links)
        self.assertAlmostEqual(lexemes["lex0001"].form_meaning, 1.0)
        self.assertAlmostEqual(lexemes["lex0001"].production, 0.0)

    def test_repeated_correct_attempts_accumulate_evidence(self) -> None:
        skills: dict[str, SkillState] = {}
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        apply_attempt(attempt, skills, lexemes, self.links)
        apply_attempt(attempt, skills, lexemes, self.links)
        self.assertAlmostEqual(skills["tone:YinPing:single"].evidence, 1.0)
        self.assertEqual(skills["tone:YinPing:single"].attempts, 2)

    def test_link_weight_attenuates_the_update(self) -> None:
        skills: dict[str, SkillState] = {}
        lexemes: dict[str, LexicalState] = {}
        links = {"lex0001": [_link("lex0001", "tone:YinPing:single", weight=0.5)]}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        apply_attempt(attempt, skills, lexemes, links)
        self.assertAlmostEqual(skills["tone:YinPing:single"].evidence, 0.25)

    def test_evidence_is_capped_at_one(self) -> None:
        skills: dict[str, SkillState] = {}
        lexemes: dict[str, LexicalState] = {}
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        for _ in range(10):
            apply_attempt(attempt, skills, lexemes, self.links)
        self.assertAlmostEqual(skills["tone:YinPing:single"].evidence, 1.0)


class ContractTest(unittest.TestCase):
    def test_attempt_is_immutable_data(self) -> None:
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        with self.assertRaises(AttributeError):
            attempt.correct = False  # type: ignore[misc]

    def test_attempt_targets_a_word(self) -> None:
        attempt = WordAttempt(word="lex0001", exercise="WordProduce", correct=True)
        self.assertEqual(attempt.target, "lex0001")


if __name__ == "__main__":
    unittest.main()
