"""Tests for the coverage script (P10)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.cover import (
    MIN_COMPOUNDS,
    MIN_SINGLES,
    build,
    report,
    self_check,
    summarize,
    validate,
    write,
)
from scripts.pool import Candidate


def _single(hanzi: str, spelling: str, tone: str, order: int) -> Candidate:
    return Candidate(hanzi, spelling, None, order, (tone,))


def _compound(hanzi: str, spelling: str, tones: tuple[str, ...], order: int) -> Candidate:
    return Candidate(hanzi, spelling, None, order, tones)


def _pool() -> tuple[list[Candidate], list[Candidate]]:
    """A tiny pool that covers every layer except the 5-syllable cells."""
    finals = ["a", "i", "u", "y", "au", "eu", "e", "oe", "ia", "ie", "ua", "ue", "iu", "ioe",
              "an", "en", "on", "aq", "oq", "eq", "iq", "er", "m", "n", "ng"]
    singles: list[Candidate] = []
    order = 1
    tones = ["陰平", "陽平", "陰上", "陽上", "陰去", "陽去", "陰入", "陽入"]
    code = 0x4E00
    for final in finals:
        for tone in tones:
            # Each candidate must be exactly one character; use distinct CJK
            # code points so the syllable/compound split stays unambiguous.
            singles.append(_single(chr(code), final, tone, order))
            code += 1
            order += 1
    compounds = [
        _compound("阿八", "a paq", ("陰平", "陰入"), order + index)
        for index in range(MIN_COMPOUNDS)
    ]
    return singles, compounds


class BuildTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    ids: ClassVar[set[str]]

    @classmethod
    def setUpClass(cls) -> None:
        singles, compounds = _pool()
        cls.document = build(singles, compounds)
        cls.ids = {entry["id"] for entry in cls.document["entries"]}

    def test_meets_minimums(self) -> None:
        self.assertGreaterEqual(self.document["summary"]["singles"], MIN_SINGLES)
        self.assertGreaterEqual(self.document["summary"]["compounds"], MIN_COMPOUNDS)

    def test_ids_are_unique_and_sequential(self) -> None:
        ids = [entry["id"] for entry in self.document["entries"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids[0], "w0001")

    def test_selection_is_deterministic(self) -> None:
        singles, compounds = _pool()
        again = build(singles, compounds)
        self.assertEqual(again, self.document)

    def test_covers_use_known_layers(self) -> None:
        for entry in self.document["entries"]:
            for cover in entry["covers"]:
                self.assertIn(cover.split(":")[0], {"L1", "L2", "L3", "L4", "L5", "L6"})

    def test_l4_only_counts_compounds(self) -> None:
        for entry in self.document["entries"]:
            if entry["structure"] == "syllable":
                self.assertFalse([c for c in entry["covers"] if c.startswith("L4:")])

    def test_summary_recomputes_from_entries(self) -> None:
        recomputed = summarize(
            self.document["entries"], self.document["summary"].get("teaching_entries", 0)
        )
        # Provenance and counts are not coverage; compare the coverage view.
        ignored = {"pool_exclusions", "teaching_words"}
        self.assertEqual(
            {k: v for k, v in self.document["summary"].items() if k not in ignored},
            recomputed,
        )

    def test_document_is_valid(self) -> None:
        self.assertEqual(validate(self.document), [])

    def test_self_check_passes(self) -> None:
        self.assertEqual(self_check(self.document), [])

    def test_compound_entries_carry_syllables(self) -> None:
        for entry in self.document["entries"]:
            if entry["structure"] != "compound":
                continue
            self.assertEqual(len(entry["syllables"]), len(entry["hanzi"]))
            for syllable in entry["syllables"]:
                self.assertEqual(
                    set(syllable), {"hanzi", "roman", "initial", "final", "tone_class8"}
                )

    def test_single_entries_carry_initial_and_final(self) -> None:
        for entry in self.document["entries"]:
            if entry["structure"] != "syllable":
                continue
            self.assertIn("initial", entry)
            self.assertIn("final", entry)

    def test_weight_and_unit_are_reported(self) -> None:
        for entry in self.document["entries"]:
            self.assertIn("weight", entry)
            self.assertIn("weight_unit", entry)


class ValidationTest(unittest.TestCase):
    def test_tampered_summary_is_caught(self) -> None:
        singles, compounds = _pool()
        document = build(singles, compounds)
        document["summary"]["by_layer"]["L1"]["hit"] += 1
        self.assertTrue(validate(document))

    def test_self_check_detects_tampering(self) -> None:
        singles, compounds = _pool()
        document = build(singles, compounds)
        document["summary"]["by_layer"]["L4"]["hit"] = 0
        self.assertTrue(self_check(document))

    def test_missing_skills_is_caught(self) -> None:
        singles, compounds = _pool()
        document = build(singles, compounds)
        document["entries"][0]["skills"] = []
        self.assertTrue(validate(document))


class WriteTest(unittest.TestCase):
    def test_written_file_round_trips_byte_identically(self) -> None:
        singles, compounds = _pool()
        document = build(singles, compounds)
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.yaml"
            second = Path(directory) / "b.yaml"
            write(document, first)
            write(document, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(yaml.safe_load(first.read_text(encoding="utf-8")), document)


class ReportTest(unittest.TestCase):
    def test_report_lists_six_layers_and_weights(self) -> None:
        singles, compounds = _pool()
        document = build(singles, compounds)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.md"
            report(document, path)
            text = path.read_text(encoding="utf-8")
            for layer in ("L1", "L2", "L3", "L4", "L5", "L6"):
                self.assertIn(layer, text)
            self.assertIn("权重", text)


if __name__ == "__main__":
    unittest.main()
