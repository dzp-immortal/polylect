"""Tests for the candidate pools (P08)."""

from __future__ import annotations

import os
import unittest
from typing import ClassVar

from scripts.ngli import Dictionary, Entry
from scripts.pool import (
    Candidate,
    build_compound_pool,
    build_pools,
    build_single_pool,
    summary,
)
from scripts.qieyun import Reading, tone8_by_hanzi


def _readings() -> list[Reading]:
    return [
        Reading("阿", "影", "平", "陰平"),
        Reading("八", "幫", "入", "陰入"),
        Reading("茶", "澄", "平", "陽平"),
        Reading("多", "端", "平", "陰平"),
        Reading("讀", "定", "入", "陽入"),
        Reading("好", "曉", "上", "陰上"),
        Reading("人", "日", "平", "陽平"),
        Reading("水", "書", "上", "陰上"),
    ]


def _tone_of(hanzi: str) -> frozenset[str]:
    index = tone8_by_hanzi(_readings())
    return index.get(hanzi, frozenset())


def _dictionary() -> Dictionary:
    entries = [
        Entry("阿", "a", None, 1),
        Entry("八", "paq", None, 2),
        Entry("茶", "zo", None, 3),
        Entry("多", "tu", None, 4),
        Entry("讀", "doq", None, 5),
        Entry("好", "hau", None, 6),
        Entry("人", "gnin", None, 7),
        Entry("水", "sy", None, 8),
        # Polyphonic character: must not enter either pool.
        Entry("行", "ghaon", None, 9),
        Entry("行", "yin", None, 10),
        # Character without a Guangyun record.
        Entry("𠀀", "ka", None, 11),
        # Compounds.
        Entry("阿八", "a paq", "1000", 12),
        Entry("八茶", "paq zo", "0%", 13),
        Entry("讀好", "doq hau", None, 14),
        Entry("行八", "ghaon paq", None, 15),
        Entry("阿行", "a yin", None, 16),
        Entry("阿𠀀", "a ka", None, 17),
        Entry("阿八茶", "a paq zo", None, 18),
        Entry("阿阿阿阿阿阿", "a a a a a a", None, 19),
    ]
    return Dictionary(tuple(entries))


class SinglePoolTest(unittest.TestCase):
    dictionary: ClassVar[Dictionary]
    pool: ClassVar[list[Candidate]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.dictionary = _dictionary()
        cls.pool = build_single_pool(cls.dictionary, _tone_of)

    def test_only_unambiguous_characters(self) -> None:
        names = {candidate.hanzi for candidate in self.pool}
        self.assertEqual(names, {"阿", "八", "茶", "多", "讀", "好", "人", "水"})

    def test_polyphonic_and_unrecorded_are_excluded(self) -> None:
        names = {candidate.hanzi for candidate in self.pool}
        self.assertNotIn("行", names)
        self.assertNotIn("𠀀", names)

    def test_candidates_are_single_characters(self) -> None:
        for candidate in self.pool:
            self.assertTrue(candidate.is_single)
            self.assertEqual(len(candidate.tones8), 1)

    def test_order_is_deterministic(self) -> None:
        first = [candidate.hanzi for candidate in self.pool]
        second = [
            candidate.hanzi
            for candidate in build_single_pool(
                self.dictionary, _tone_of
            )
        ]
        self.assertEqual(first, second)
        orders = [candidate.order for candidate in self.pool]
        self.assertEqual(orders, sorted(orders))


class CompoundPoolTest(unittest.TestCase):
    dictionary: ClassVar[Dictionary]
    pool: ClassVar[list[Candidate]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.dictionary = _dictionary()
        cls.pool = build_compound_pool(cls.dictionary, _tone_of)

    def test_keeps_compounds_with_unique_tone_classes(self) -> None:
        # The compound row fixes each reading, so a character that is
        # polyphonic in isolation is fine when both readings share one
        # tone class; uniqueness of the class is what matters.
        names = {candidate.hanzi for candidate in self.pool}
        self.assertEqual(names, {"阿八", "八茶", "讀好", "阿八茶"})

    def test_characters_without_tone8_are_excluded(self) -> None:
        names = {candidate.hanzi for candidate in self.pool}
        self.assertNotIn("阿𠀀", names)

    def test_length_and_tone_alignment(self) -> None:
        for candidate in self.pool:
            self.assertEqual(len(candidate.tones8), len(candidate.hanzi))
            self.assertGreaterEqual(len(candidate.hanzi), 2)
            self.assertLessEqual(len(candidate.hanzi), 5)

    def test_spelling_has_one_token_per_character(self) -> None:
        for candidate in self.pool:
            self.assertEqual(len(candidate.spelling.split()), len(candidate.hanzi))

    def test_repeated_characters_are_allowed(self) -> None:
        entries = _dictionary().entries + (Entry("阿阿", "a a", None, 20),)
        pool = build_compound_pool(
            Dictionary(entries), _tone_of
        )
        self.assertIn("阿阿", {candidate.hanzi for candidate in pool})

    def test_order_is_deterministic(self) -> None:
        first = [candidate.hanzi for candidate in self.pool]
        second = [
            candidate.hanzi
            for candidate in build_compound_pool(
                self.dictionary, _tone_of
            )
        ]
        self.assertEqual(first, second)
        keys = [candidate.sort_key() for candidate in self.pool]
        self.assertEqual(keys, sorted(keys))

    def test_weight_key_puts_missing_last(self) -> None:
        weighted = Candidate("阿八", "a paq", "1000", 1, ("陰平", "陰入"))
        unweighted = Candidate("八茶", "paq zo", None, 2, ("陰入", "陽平"))
        self.assertLess(weighted.sort_key(), unweighted.sort_key())


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class RealDataPoolTest(unittest.TestCase):
    singles: ClassVar[list[Candidate]]
    compounds: ClassVar[list[Candidate]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.singles, cls.compounds = build_pools()

    def test_single_pool_size(self) -> None:
        self.assertEqual(len(self.singles), 5415)

    def test_single_pool_tone_distribution(self) -> None:
        counts = summary(self.singles, self.compounds)["singles_by_tone8"]
        self.assertEqual(
            counts,
            {
                "陰平": 1103,
                "陰上": 559,
                "陰去": 581,
                "陰入": 579,
                "陽平": 1177,
                "陽上": 453,
                "陽去": 478,
                "陽入": 485,
            },
        )

    def test_compound_pool_is_non_empty_and_sane(self) -> None:
        self.assertGreater(len(self.compounds), 0)
        for candidate in self.compounds:
            self.assertEqual(len(candidate.tones8), len(candidate.hanzi))

    def test_pools_are_deterministic(self) -> None:
        singles, compounds = build_pools()
        self.assertEqual([c.hanzi for c in singles], [c.hanzi for c in self.singles])
        self.assertEqual([c.hanzi for c in compounds], [c.hanzi for c in self.compounds])


class SummaryTest(unittest.TestCase):
    def test_summary_counts_lengths_and_tones(self) -> None:
        singles = [Candidate("阿", "a", None, 1, ("陰平",))]
        compounds = [
            Candidate("阿八", "a paq", None, 1, ("陰平", "陰入")),
            Candidate("八茶", "paq zo", None, 2, ("陰入", "陽平")),
        ]
        result = summary(singles, compounds)
        self.assertEqual(result["singles"], 1)
        self.assertEqual(result["compounds"], 2)
        self.assertEqual(result["compound_by_length"], {2: 2})
        self.assertEqual(result["singles_by_tone8"], {"陰平": 1})


if __name__ == "__main__":
    unittest.main()
