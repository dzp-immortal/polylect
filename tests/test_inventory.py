"""Tests for the inventory builder and its invariants (P05)."""

from __future__ import annotations

import copy
import os
import unittest
from typing import Any, ClassVar

from scripts.inventory import (
    DURATION,
    FINALS,
    INITIAL_VARIANTS,
    INITIALS,
    TONES5,
    TONES8,
    build,
    build_from_reference,
    validate,
)
from scripts.ngli import Dictionary, Entry

_SYLLABIC = {"m", "n", "ng"}


def _synthetic_dictionary() -> Dictionary:
    """Entries that realise every example without touching the snapshot."""
    entries: dict[tuple[str, str], Entry] = {}
    line = 0
    for _final, _ipa, _openness, example in FINALS:
        line += 1
        spelling = _final if _final in _SYLLABIC else "p" + _final
        entries[(example, spelling)] = Entry(example, spelling, None, line)
    for symbol, _ipa, _manner, _place, _voiced, example in INITIALS:
        line += 1
        if symbol == "∅":
            spelling = "i"
        elif symbol in _SYLLABIC:
            spelling = symbol
        else:
            spelling = symbol + "a"
        entries[(example, spelling)] = Entry(example, spelling, None, line)
    return Dictionary(tuple(entries.values()))


class InventoryShapeTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build(_synthetic_dictionary())

    def test_counts(self) -> None:
        self.assertEqual(len(self.document["finals"]), 43)
        self.assertEqual(len(self.document["initials"]), 27)
        self.assertEqual(len(self.document["initial_variants"]), 5)
        self.assertEqual(len(self.document["optional_initials"]), 1)
        self.assertEqual(len(self.document["tones8"]), 8)
        self.assertEqual(len(self.document["tones5"]), 5)
        self.assertEqual(len(self.document["template_shapes"]), 4)

    def test_every_entry_has_a_source(self) -> None:
        for section in ("finals", "initials", "tones5"):
            for item in self.document[section]:
                self.assertIn("source", item, section)
                self.assertTrue(item["source"])

    def test_ipa_never_uses_only_the_electronic_lexicon(self) -> None:
        for item in self.document["finals"]:
            self.assertIn(item["source"], {"NgliWiki", "ChenGussenhoven2015"})
        for item in self.document["initials"]:
            self.assertIn(item["source"], {"NgliWiki", "ChenGussenhoven2015"})

    def test_variants_point_at_real_initials(self) -> None:
        symbols = {item["symbol"] for item in self.document["initials"]}
        for variant in self.document["initial_variants"]:
            self.assertIn(variant["base"], symbols)

    def test_duration_model(self) -> None:
        per_tone = self.document["duration"]["per_tone"]
        self.assertEqual(set(per_tone), {row[0] for row in TONES8})
        for tone, value in per_tone.items():
            if tone.endswith("Ru"):
                self.assertGreaterEqual(value, 0.40)
                self.assertLessEqual(value, 0.60)
            else:
                self.assertEqual(value, 1.0)

    def test_document_is_valid(self) -> None:
        self.assertEqual(validate(self.document), [])

    def test_tones5_use_citation_domain_only(self) -> None:
        allowed = {(5, 3), (3, 4), (2, 3), (5, 5), (1, 2)}
        for tone in self.document["tones5"]:
            self.assertEqual(tone["tone_kind"], "citation")
            self.assertIn(tuple(tone["contour"]), allowed)

    def test_tones5_merge_covers_eight(self) -> None:
        merged = [name for tone in self.document["tones5"] for name in tone["merged_from"]]
        self.assertEqual(sorted(merged), sorted(row[0] for row in TONES8))
        corpus = {tone["symbol"]: tone for tone in self.document["tones5"]}
        self.assertEqual(corpus["YinQu"]["merged_from"], ["YinQu", "YinShang"])
        self.assertEqual(corpus["YangQu"]["merged_from"], ["YangQu", "YangPing", "YangShang"])


class InventoryValidationTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build(_synthetic_dictionary())

    def test_bad_count_is_caught(self) -> None:
        broken = copy.deepcopy(self.document)
        broken["finals"] = broken["finals"][:-1]
        self.assertTrue(any("finals" in error for error in validate(broken)))

    def test_bad_duration_is_caught(self) -> None:
        broken = copy.deepcopy(self.document)
        broken["duration"]["per_tone"]["YinRu"] = 0.8
        self.assertTrue(validate(broken))

    def test_unknown_variant_base_is_caught(self) -> None:
        broken = copy.deepcopy(self.document)
        broken["initial_variants"][0]["base"] = "nope"
        self.assertTrue(any("base" in error for error in validate(broken)))

    def test_bad_contour_is_caught(self) -> None:
        broken = copy.deepcopy(self.document)
        broken["tones5"][0]["contour"] = [9, 9]
        self.assertTrue(validate(broken))


class InventoryConstantsTest(unittest.TestCase):
    def test_constants_are_unique(self) -> None:
        self.assertEqual(len({row[0] for row in FINALS}), 43)
        self.assertEqual(len({row[0] for row in INITIALS}), 27)
        self.assertEqual(len({row[0] for row in INITIAL_VARIANTS}), 5)
        self.assertEqual(len({row[0] for row in TONES8}), 8)
        self.assertEqual(len({row[0] for row in TONES5}), 5)

    def test_duration_covers_every_tone(self) -> None:
        self.assertEqual(set(DURATION), {row[0] for row in TONES8})


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class InventoryExampleTest(unittest.TestCase):
    """Every example must resolve in the pinned NGLI snapshot."""

    def test_examples_are_in_ngli(self) -> None:
        document = build_from_reference()
        # build_from_reference already enforces this; assert the output shape
        # so a silent regression cannot pass by returning an empty document.
        self.assertEqual(len(document["finals"]), 43)
        self.assertEqual(len(document["initials"]), 27)


if __name__ == "__main__":
    unittest.main()
