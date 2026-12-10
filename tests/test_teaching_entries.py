"""Tests for teaching reading entries in the word list (P14)."""

from __future__ import annotations

import unittest
from typing import Any

from scripts.cover import build, validate
from scripts.pool import Candidate
from scripts.vocabulary import Reading, TeachingWord


def _single(hanzi: str, spelling: str, tone: str, order: int) -> Candidate:
    return Candidate(hanzi, spelling, None, order, (tone,))


def _word(hanzi: str, trad: str, readings: list[tuple[str, str, str]]) -> TeachingWord:
    return TeachingWord(
        hanzi=hanzi,
        hanzi_trad=trad,
        pos="noun",
        scenario="sc0001",
        gloss="测试词",
        readings=tuple(Reading(*reading) for reading in readings),
    )


def _compound(hanzi: str, index: int) -> Candidate:
    return Candidate(f"{hanzi}{hanzi}", "se sy", None, index, ("YinPing", "YinShang"))


class TeachingEntryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.singles = [_single(chr(0x4E00 + index), "se", "YinPing", index)
                        for index in range(70)]
        self.compounds = [_compound(chr(0x5B00 + index), index) for index in range(30)]
        self.teaching = [
            _word("山水", "山水", [("山", "se", "YinPing"), ("水", "sy", "YinShang")]),
            _word("人", "人", [("人", "gnin", "YangPing")]),
        ]

    def test_teaching_words_add_reading_entries(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        origins = {entry.get("origin") for entry in document["entries"]}
        self.assertIn("teaching", origins)
        teaching = [entry for entry in document["entries"] if entry.get("origin") == "teaching"]
        self.assertEqual(len(teaching), 3)  # 山, 水, 人

    def test_teaching_entries_carry_the_word_id(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        teaching = [entry for entry in document["entries"] if entry.get("origin") == "teaching"]
        words = {entry.get("word_id") for entry in teaching}
        self.assertEqual(words, {"lex0001", "lex0002"})

    def test_teaching_entries_are_deduplicated_by_reading(self) -> None:
        duplicate = _word("山水", "山水", [("山", "se", "YinPing"), ("水", "sy", "YinShang")])
        document = build(
            self.singles, self.compounds, teaching=[*self.teaching, duplicate]
        )
        readings = [
            (entry["hanzi_trad"], entry["roman"]["text"])
            for entry in document["entries"]
            if entry.get("origin") == "teaching"
        ]
        self.assertEqual(len(readings), len(set(readings)))

    def test_teaching_entries_do_not_inflate_coverage(self) -> None:
        with_teaching = build(self.singles, self.compounds, teaching=self.teaching)
        without = build(self.singles, self.compounds)
        self.assertEqual(
            with_teaching["summary"]["by_layer"], without["summary"]["by_layer"]
        )

    def test_teaching_entries_are_valid(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        self.assertEqual(validate(document), [])

    def test_broken_teaching_word_id_is_caught(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        teaching = [entry for entry in document["entries"] if entry.get("origin") == "teaching"]
        teaching[0]["word_id"] = "lex9九"
        self.assertTrue(validate(document))

    def test_non_contiguous_teaching_word_id_is_caught(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        teaching = [entry for entry in document["entries"] if entry.get("origin") == "teaching"]
        teaching[-1]["word_id"] = "lex0042"
        self.assertTrue(validate(document))

    def test_teaching_entry_without_skill_is_caught(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        teaching = [entry for entry in document["entries"] if entry.get("origin") == "teaching"]
        teaching[0]["skills"] = []
        self.assertTrue(validate(document))

    def test_teaching_entry_bad_tone_is_caught(self) -> None:
        document = build(self.singles, self.compounds, teaching=self.teaching)
        teaching = [entry for entry in document["entries"] if entry.get("origin") == "teaching"]
        teaching[0]["tone5"] = "NoSuchTone"
        self.assertTrue(validate(document))

    def test_wordlist_without_teaching_still_builds(self) -> None:
        document = build(self.singles, self.compounds, teaching=[])
        self.assertTrue(
            all(entry.get("origin") != "teaching" for entry in document["entries"])
        )


class SummaryTest(unittest.TestCase):
    def test_summary_counts_teaching_separately(self) -> None:
        singles = [_single(chr(0x4E00 + index), "se", "YinPing", index) for index in range(70)]
        compounds = [_compound(chr(0x5B00 + index), index) for index in range(30)]
        teaching = [_word("山人", "山人", [("山", "se", "YinPing"), ("人", "gnin", "YangPing")])]
        document = build(singles, compounds, teaching=teaching)
        summary = document["summary"]
        self.assertEqual(summary["total"], len(document["entries"]))
        self.assertEqual(summary["teaching_entries"], 2)
        self.assertEqual(
            summary["singles"] + summary["compounds"] + summary["teaching_entries"],
            summary["total"],
        )


class DocumentShapeTest(unittest.TestCase):
    def test_teaching_entry_shape(self) -> None:
        singles = [_single(chr(0x4E00 + index), "se", "YinPing", index) for index in range(70)]
        compounds = [_compound(chr(0x5B00 + index), index) for index in range(30)]
        teaching = [_word("山水", "山水", [("山", "se", "YinPing"), ("水", "sy", "YinShang")])]
        document = build(singles, compounds, teaching=teaching)
        entry = next(e for e in document["entries"] if e.get("origin") == "teaching")
        self.assertEqual(entry["id"], f"w{len(singles) + len(compounds) + 1:04d}")
        self.assertEqual(entry["structure"], "syllable")
        self.assertEqual(entry["reading_type"], "colloquial")
        self.assertEqual(entry["span"]["template_id"], "YinPing-1")
        self.assertEqual(entry["tone_class8"], ["YinPing"])
        self.assertEqual(entry["tone5"], "YinPing")
        self.assertEqual(entry["roman"]["text"], "se")
        self.assertTrue(entry["skills"])

    def test_ids_are_contiguous(self) -> None:
        singles = [_single(chr(0x4E00 + index), "se", "YinPing", index) for index in range(70)]
        compounds = [_compound(chr(0x5B00 + index), index) for index in range(30)]
        teaching = [_word("山水", "山水", [("山", "se", "YinPing"), ("水", "sy", "YinShang")])]
        document = build(singles, compounds, teaching=teaching)
        ids = [entry["id"] for entry in document["entries"]]
        self.assertEqual(ids, [f"w{index:04d}" for index in range(1, len(ids) + 1)])


class EmptyGuardTest(unittest.TestCase):
    def test_teaching_entry_needs_readings(self) -> None:
        singles = [_single(chr(0x4E00 + index), "se", "YinPing", index) for index in range(70)]
        compounds = [_compound(chr(0x5B00 + index), index) for index in range(30)]
        empty: list[Any] = []
        document = build(singles, compounds, teaching=empty)
        self.assertEqual(validate(document), [])


if __name__ == "__main__":
    unittest.main()
