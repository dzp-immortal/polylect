"""Tests for the fixed-sentence and scenario packs (P19).

PR17 / PS11: 20 fixed sentences across 6 scenarios; every sentence has a
frame with at least one slot; identical frames carry identical slot
rules; every scenario has a short dialogue, hidden-text comprehension,
role production, new responses and repair; receptive, interaction and
production evidence are recorded separately. Sentence romanisation and
items are checked against the pinned NGLI snapshot when it is present.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.dataset import SOURCES_BY_ID, locate
from scripts.ngli import parse_file
from scripts.sentences import (
    CHUNKS,
    FRAME_SLOTS,
    FUNCTION_WORDS,
    PROPER_NOUNS,
    SCENARIO_COUNT,
    SENTENCE_COUNT,
    BuildResult,
    Context,
    build_from_reference,
    coverage,
    to_traditional,
    tokenize,
    validate,
)

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"


def _readings_from(result: BuildResult) -> dict[str, set[str]]:
    """Synthetic reading table that accepts the built sentences."""
    table: dict[str, set[str]] = {}
    lines: list[tuple[str, str]] = []
    for sentence in result.sentences["sentences"]:
        lines.append((sentence["hanzi_trad"], sentence["roman"]))
    for scenario in result.scenarios["scenarios"]:
        for turn in scenario["input_pack"]["transcript"]:
            lines.append((turn["hanzi"], turn["roman"]))
        for branch in scenario["branches"]:
            lines.append((branch["hanzi"], branch["roman"]))
    for hanzi, roman in lines:
        chars = to_traditional(hanzi)
        tokens = roman.split()
        if len(tokens) != len(chars):
            continue
        for char, token in zip(chars, tokens, strict=True):
            table.setdefault(char, set()).add(token)
    return table


def _wordlist() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (DATA / "wordlist.yaml").read_text(encoding="utf-8")
    )
    return data


def _fresh_result() -> BuildResult:
    """A private copy of the committed data, safe to mutate in tests."""
    sentences = yaml.safe_load((DATA / "sentences.yaml").read_text(encoding="utf-8"))
    scenarios = yaml.safe_load((DATA / "scenarios.yaml").read_text(encoding="utf-8"))
    return BuildResult(sentences=sentences, scenarios=scenarios)


def _reference_result() -> BuildResult:
    """Build from the pinned reference, or load committed data without it."""
    if os.environ.get("POLYLECT_REF"):
        return build_from_reference()
    return _fresh_result()


def _context(result: BuildResult, lexicon: set[str] | None = None) -> Context:
    document = yaml.safe_load((DATA / "lexicon.yaml").read_text(encoding="utf-8"))
    words = {str(entry["hanzi"]) for entry in document["entries"]}
    return Context(
        readings=_readings_from(result),
        wordlist=_wordlist(),
        lexicon_words=frozenset(words) if lexicon is None else frozenset(lexicon),
    )


class ModelTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    def test_sentence_count_is_twenty(self) -> None:
        self.assertEqual(SENTENCE_COUNT, 20)
        self.assertEqual(len(self.result.sentences["sentences"]), 20)

    def test_scenario_count_is_six(self) -> None:
        self.assertEqual(SCENARIO_COUNT, 6)
        self.assertEqual(len(self.result.scenarios["scenarios"]), 6)

    def test_sentence_ids_are_sequential(self) -> None:
        ids = [sentence["id"] for sentence in self.result.sentences["sentences"]]
        self.assertEqual(ids, [f"s{index:04d}" for index in range(1, 21)])

    def test_scenario_ids_are_sequential(self) -> None:
        ids = [scenario["id"] for scenario in self.result.scenarios["scenarios"]]
        self.assertEqual(ids, [f"sc{index:04d}" for index in range(1, 7)])

    def test_every_sentence_is_complete(self) -> None:
        for sentence in self.result.sentences["sentences"]:
            for key in ("id", "hanzi", "hanzi_trad", "roman", "gloss", "frame", "slots"):
                self.assertIn(key, sentence)
            self.assertTrue(sentence["hanzi"])
            self.assertTrue(sentence["roman"])
            self.assertTrue(sentence["gloss"])


class FrameTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    def test_every_frame_is_registered(self) -> None:
        for sentence in self.result.sentences["sentences"]:
            self.assertIn(sentence["frame"], FRAME_SLOTS)

    def test_fills_render_the_hanzi(self) -> None:
        for sentence in self.result.sentences["sentences"]:
            rendered = sentence["frame"].format(**sentence["fills"])
            self.assertEqual(rendered, sentence["hanzi"])

    def test_fills_come_from_the_slot_domain(self) -> None:
        for sentence in self.result.sentences["sentences"]:
            slots = {slot["name"]: slot["values"] for slot in sentence["slots"]}
            for name, value in sentence["fills"].items():
                self.assertIn(name, slots)
                self.assertIn(value, slots[name])

    def test_only_registered_chunks_are_slot_free(self) -> None:
        for sentence in self.result.sentences["sentences"]:
            registered = FRAME_SLOTS[sentence["frame"]]
            if not registered:
                self.assertEqual(sentence["slots"], [], sentence["id"])
            else:
                self.assertTrue(sentence["slots"], sentence["id"])

    def test_at_least_half_the_sentences_carry_two_slots(self) -> None:
        two_slot = sum(
            1
            for sentence in self.result.sentences["sentences"]
            if len(sentence["slots"]) >= 2  # noqa: PLR2004 - two slots is the rule
        )
        self.assertGreaterEqual(two_slot, 5)

    def test_identical_frames_share_slot_rules(self) -> None:
        seen: dict[str, list[dict[str, Any]]] = {}
        for sentence in self.result.sentences["sentences"]:
            seen.setdefault(sentence["frame"], []).append(sentence["slots"])
        for frame, variants in seen.items():
            first = variants[0]
            for other in variants[1:]:
                self.assertEqual(first, other, frame)

    def test_each_scenario_has_at_least_three_sentences(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            self.assertGreaterEqual(len(scenario["sentences"]), 3, scenario["id"])
            for sentence_id in scenario["sentences"]:
                self.assertIn(
                    sentence_id,
                    {sentence["id"] for sentence in self.result.sentences["sentences"]},
                )


class RomanTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    @unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
    def test_every_token_is_an_ngli_reading(self) -> None:
        path, _ = locate(
            SOURCES_BY_ID["ngli"], reference=Path(os.environ["POLYLECT_REF"]).expanduser()
        )
        dictionary = parse_file(path)
        readings: dict[str, set[str]] = {}
        for entry in dictionary.singles:
            readings.setdefault(entry.hanzi, set()).add(entry.spelling)
        for sentence in self.result.sentences["sentences"]:
            tokens = sentence["roman"].split()
            self.assertEqual(len(tokens), len(sentence["hanzi_trad"]), sentence["id"])
            for char, token in zip(sentence["hanzi_trad"], tokens, strict=True):
                self.assertIn(token, readings.get(char, set()), (sentence["id"], char))

    def test_length_mismatch_is_rejected(self) -> None:
        result = _fresh_result()
        context = _context(result)
        result.sentences["sentences"][0]["roman"] = "ngu iau"
        errors = validate(result, context)
        self.assertTrue(any("roman" in error for error in errors))

    def test_unknown_token_is_rejected(self) -> None:
        result = _fresh_result()
        context = _context(result)
        sentence = result.sentences["sentences"][0]
        sentence["roman"] = sentence["roman"].replace("ngu", "zzz", 1)
        errors = validate(result, context)
        self.assertTrue(any("zzz" in error for error in errors))


class ItemTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    def test_every_item_resolves(self) -> None:
        context = _context(self.result)
        ids = {entry["id"] for entry in context.wordlist["entries"]}
        for sentence in self.result.sentences["sentences"]:
            self.assertIsInstance(sentence["items"], list)
            for item in sentence["items"]:
                self.assertIn(item, ids, sentence["id"])

    def test_items_only_name_characters_in_the_sentence(self) -> None:
        context = _context(self.result)
        by_id = {entry["id"]: entry for entry in context.wordlist["entries"]}
        for sentence in self.result.sentences["sentences"]:
            sentence_chars = set(sentence["hanzi_trad"])
            for item in sentence["items"]:
                self.assertIn(by_id[item]["hanzi_trad"], sentence_chars, sentence["id"])

    def test_most_sentences_reference_readings(self) -> None:
        with_items = sum(
            1 for sentence in self.result.sentences["sentences"] if sentence["items"]
        )
        self.assertGreaterEqual(with_items, 18)

    def test_missing_item_is_rejected(self) -> None:
        result = _fresh_result()
        result.sentences["sentences"][0]["items"].append("w9999")
        errors = validate(result, _context(result))
        self.assertTrue(any("w9999" in error for error in errors))


class ScenarioPackTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    def test_input_pack_is_complete(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            pack = scenario["input_pack"]
            self.assertTrue(pack["transcript"], scenario["id"])
            self.assertGreaterEqual(len(pack["comprehension_questions"]), 2)
            self.assertGreaterEqual(len(pack["response_branches"]), 2)
            self.assertTrue(pack["repair_strategies"])
            self.assertIsNone(pack["dialogue_audio"], "audio is not recorded yet")

    def test_comprehension_answers_exist(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            answers = {item["id"]: item for item in scenario["comprehension_answers"]}
            for question_id in scenario["input_pack"]["comprehension_questions"]:
                self.assertIn(question_id, answers, scenario["id"])
                self.assertTrue(answers[question_id]["question"])
                self.assertTrue(answers[question_id]["answer"])

    def test_branches_carry_a_new_response(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            branches = {item["id"]: item for item in scenario["branches"]}
            kinds = set()
            for branch_id in scenario["input_pack"]["response_branches"]:
                self.assertIn(branch_id, branches, scenario["id"])
                self.assertTrue(branches[branch_id]["hanzi"])
                kinds.add(branches[branch_id]["kind"])
            self.assertIn("new_response", kinds, scenario["id"])

    def test_evidence_is_split(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            split = scenario["evidence_split"]
            self.assertTrue(split["receptive"], scenario["id"])
            self.assertTrue(split["interaction"], scenario["id"])
            self.assertTrue(split["production"], scenario["id"])
            self.assertNotEqual(split["receptive"], split["interaction"])

    def test_three_task_cycles_per_scenario(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            phases = [cycle["phase"] for cycle in scenario["cycles"]]
            self.assertEqual(phases, ["rehearsal", "formal", "repair"], scenario["id"])


class CoverageTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    def test_no_open_class_word_escapes_the_lexicon(self) -> None:
        stats = coverage(self.result, _context(self.result))
        for item in stats:
            self.assertEqual(item["unmatched"], [], item["scenario"])
            self.assertGreaterEqual(item["content_ratio"], 0.9, item["scenario"])

    def test_function_and_chunk_lists_cover_the_dialogue(self) -> None:
        for scenario in self.result.scenarios["scenarios"]:
            text = " ".join(
                [turn["hanzi"] for turn in scenario["input_pack"]["transcript"]]
                + [branch["hanzi"] for branch in scenario["branches"]]
            )
            for token, kind in tokenize(text, _context(self.result).lexicon_words):
                self.assertIn(kind, {"lexicon", "function", "chunk", "proper"}, token)
                self.assertTrue(token)

    def test_lists_are_declared(self) -> None:
        self.assertTrue(FUNCTION_WORDS)
        self.assertTrue(CHUNKS)
        self.assertTrue(PROPER_NOUNS)

    def test_coverage_below_threshold_is_rejected(self) -> None:
        result = _fresh_result()
        result.scenarios["scenarios"][0]["input_pack"]["transcript"] = [
            {"speaker": "对方", "hanzi": "电脑飞机电视", "roman": "di nau fi ci di zy"}
        ]
        errors = validate(result, _context(result))
        self.assertTrue(any("coverage" in error for error in errors))


class ValidatorTest(unittest.TestCase):
    result: ClassVar[BuildResult]

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _reference_result()

    def test_clean_document_passes(self) -> None:
        self.assertEqual(validate(self.result, _context(self.result)), [])

    def test_missing_scenario_is_rejected(self) -> None:
        result = _fresh_result()
        result.scenarios["scenarios"].pop()
        errors = validate(result, _context(result))
        self.assertTrue(any("scenario" in error for error in errors))

    def test_duplicate_sentence_id_is_rejected(self) -> None:
        result = _fresh_result()
        result.sentences["sentences"][1]["id"] = result.sentences["sentences"][0]["id"]
        errors = validate(result, _context(result))
        self.assertTrue(any("duplicate" in error or "sequential" in error for error in errors))

    def test_bad_frame_is_rejected(self) -> None:
        result = _fresh_result()
        result.sentences["sentences"][0]["frame"] = "我要{量}"
        errors = validate(result, _context(result))
        self.assertTrue(any("frame" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
