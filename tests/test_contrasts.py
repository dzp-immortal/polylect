"""Tests for contrast discovery (P09)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.contrasts import (
    FAMILIES,
    OUTPUT,
    REGISTER_YANG,
    REGISTER_YIN,
    build,
    discover,
    validate,
    write,
)
from scripts.pool import Candidate, build_pools
from scripts.spelling import split


def _candidate(hanzi: str, spelling: str, tone: str, order: int) -> Candidate:
    return Candidate(hanzi, spelling, None, order, (tone,))


_SINGLES: list[Candidate] = [
    # voicing: same final `i`, t/d and t/s pairs across registers.
    _candidate("底", "ti", "陰上", 1),
    _candidate("第", "di", "陽去", 2),
    _candidate("体", "thi", "陰上", 3),
    _candidate("題", "di", "陽平", 4),
    # entering: same initial + register, plain vs entering final.
    _candidate("波", "po", "陰平", 5),
    _candidate("北", "poq", "陰入", 6),
    _candidate("婆", "bo", "陽平", 7),
    _candidate("薄", "boq", "陽入", 8),
    _candidate("巴", "pa", "陰平", 9),
    _candidate("八", "paq", "陰入", 10),
    _candidate("爬", "ba", "陽平", 11),
    _candidate("拔", "baq", "陽入", 12),
    _candidate("東", "ton", "陰平", 13),
    _candidate("篤", "toq", "陰入", 14),
    # aq/eq
    _candidate("鴨", "aq", "陰入", 15),
    _candidate("厄", "eq", "陰入", 16),
    _candidate("匣", "ghaq", "陽入", 17),
    _candidate("合", "gheq", "陽入", 18),
    # an/aon
    _candidate("打", "tan", "陰上", 19),
    _candidate("党", "taon", "陰上", 20),
    _candidate("棚", "ban", "陽平", 21),
    _candidate("旁", "baon", "陽平", 22),
    # oe/uoe
    _candidate("漢", "hoe", "陰去", 23),
    _candidate("奐", "huoe", "陰去", 24),
    _candidate("安", "oe", "陰平", 25),
    _candidate("碗", "uoe", "陰上", 26),
    # iu/ioe
    _candidate("居", "ciu", "陰平", 27),
    _candidate("捐", "cioe", "陰平", 28),
    _candidate("懼", "jiu", "陽去", 29),
    _candidate("倦", "jioe", "陽去", 30),
]


class DiscoveryTest(unittest.TestCase):
    found: ClassVar[dict[str, list[tuple[Any, Any]]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.found = discover(_SINGLES)

    def test_all_six_families_are_reported(self) -> None:
        self.assertEqual(set(self.found), set(FAMILIES))

    def test_voicing_pairs_cross_registers(self) -> None:
        pairs = self.found["voicing"]
        self.assertGreaterEqual(len(pairs), 1)
        for left, right in pairs:
            registers = {left.tones[0], right.tones[0]}
            self.assertTrue(registers & REGISTER_YIN, (left.tones, right.tones))
            self.assertTrue(registers & REGISTER_YANG, (left.tones, right.tones))

    def test_voicing_pairs_share_the_final(self) -> None:
        for left, right in self.found["voicing"]:
            self.assertEqual(left.finals, right.finals)

    def test_entering_pairs_share_initial_and_register(self) -> None:
        pairs = self.found["entering"]
        self.assertGreaterEqual(len(pairs), 1)
        for left, right in pairs:
            self.assertEqual(left.initials, right.initials)
            self.assertEqual(right.tones[0] in {"陰入", "陽入"}, True)
            left_register = "yin" if left.tones[0] in REGISTER_YIN else "yang"
            right_register = "yin" if right.tones[0] in REGISTER_YIN else "yang"
            self.assertEqual(left_register, right_register)

    def test_entering_pairs_differ_in_the_coda_only(self) -> None:
        plain, entering = self.found["entering"][0]
        self.assertFalse(plain.finals[0].endswith("q"))
        self.assertTrue(entering.finals[0].endswith("q"))

    def test_final_families_pair_the_named_finals(self) -> None:
        expectations = {
            "aq_eq": ("aq", "eq"),
            "an_aon": ("an", "aon"),
            "oe_uoe": ("oe", "uoe"),
            "iu_ioe": ("iu", "ioe"),
        }
        for family, (left_final, right_final) in expectations.items():
            pairs = self.found[family]
            self.assertGreaterEqual(len(pairs), 1, family)
            for left, right in pairs:
                self.assertEqual(left.finals[0], left_final)
                self.assertEqual(right.finals[0], right_final)
                self.assertEqual(left.initials, right.initials)
                self.assertEqual(left.tones, right.tones)


class BuildTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build(_SINGLES)

    def test_summary_shape(self) -> None:
        summary = self.document["summary"]
        self.assertEqual(set(summary), set(FAMILIES))
        for family, (required, target) in FAMILIES.items():
            self.assertEqual(summary[family]["required"], required)
            self.assertEqual(summary[family]["target"], target)

    def test_voicing_required_is_three(self) -> None:
        self.assertEqual(self.document["summary"]["voicing"]["required"], 3)

    def test_contrast_ids_are_unique_and_capped_at_target(self) -> None:
        ids = [item["id"] for item in self.document["contrasts"]]
        self.assertEqual(len(ids), len(set(ids)))
        counts: dict[str, int] = {}
        for item in self.document["contrasts"]:
            counts[item["kind"]] = counts.get(item["kind"], 0) + 1
        for family, count in counts.items():
            self.assertLessEqual(count, FAMILIES[family][1])

    def test_document_is_valid(self) -> None:
        self.assertEqual(validate(self.document), [])

    def test_gap_is_reported_when_below_target(self) -> None:
        sparse = [
            _candidate("漢", "hoe", "陰去", 1),
            _candidate("奐", "huoe", "陰去", 2),
        ]
        document = build(sparse)
        self.assertFalse(document["summary"]["aq_eq"]["pass"])
        self.assertEqual(document["summary"]["aq_eq"]["missing"], 2)


class DeterminismTest(unittest.TestCase):
    def test_two_builds_match(self) -> None:
        self.assertEqual(build(_SINGLES), build(_SINGLES))

    def test_written_file_round_trips(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.yaml"
            second = Path(directory) / "b.yaml"
            write(build(_SINGLES), first)
            write(build(_SINGLES), second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(yaml.safe_load(first.read_text(encoding="utf-8")), build(_SINGLES))


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class RealDataContrastTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        singles, _compounds = build_pools()
        cls.document = build(singles)

    def test_every_family_passes(self) -> None:
        failed = [
            family
            for family, entry in self.document["summary"].items()
            if not entry["pass"]
        ]
        self.assertEqual(failed, [])

    def test_voicing_pairs_are_real(self) -> None:
        singles, _compounds = build_pools()
        spellings = {candidate.hanzi: candidate.spelling for candidate in singles}
        for item in self.document["contrasts"]:
            if item["kind"] != "voicing":
                continue
            left = split(spellings[item["a"]])
            right = split(spellings[item["b"]])
            self.assertEqual(left.final, right.final)

    def test_committed_file_matches_the_generator(self) -> None:
        committed = yaml.safe_load(OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual(committed, self.document)


if __name__ == "__main__":
    unittest.main()
