"""Tests for the NGLI dictionary parser (P02)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from scripts.ngli import Dictionary, parse_file, parse_text

SAMPLE = """# Rime dictionary
# encoding: utf-8
---
name: demo
version: "1"
...

# comment in body	with tab
屋裏向		90000
裏向		150000
上海	zaon he
上	zaon
海	he
召	zau	0%
召	zau
"""


def _real_data_path() -> Path | None:
    root = os.environ.get("POLYLECT_REF")
    if not root:
        return None
    path = Path(root).expanduser() / "data" / "ngli-wugniu_zaonhe-2026.10.16.dict.yaml"
    return path if path.is_file() else None


_REAL_DATA = _real_data_path()


class NgliParserTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dictionary: Dictionary = parse_text(SAMPLE)

    def test_header_is_skipped(self) -> None:
        self.assertNotIn("name", {entry.hanzi for entry in self.dictionary.entries})

    def test_body_comments_are_skipped(self) -> None:
        self.assertNotIn("#", {entry.hanzi for entry in self.dictionary.entries})

    def test_rows_without_spelling_are_skipped(self) -> None:
        self.assertNotIn("屋裏向", self.dictionary.by_hanzi())
        self.assertNotIn("裏向", self.dictionary.by_hanzi())

    def test_singles_and_compounds_are_separate(self) -> None:
        singles = {entry.hanzi for entry in self.dictionary.singles}
        compounds = {entry.hanzi for entry in self.dictionary.compounds}
        self.assertEqual(singles, {"上", "海", "召"})
        self.assertEqual(compounds, {"上海"})

    def test_weight_kept_as_raw_string(self) -> None:
        rows = self.dictionary.by_hanzi()["召"]
        weights = {row.weight for row in rows}
        self.assertEqual(weights, {"0%", None})

    def test_duplicate_readings_preserved(self) -> None:
        self.assertEqual(len(self.dictionary.by_hanzi()["召"]), 2)

    def test_empty_text_is_empty_dictionary(self) -> None:
        self.assertEqual(parse_text("").entries, ())


@unittest.skipUnless(_REAL_DATA is not None, "POLYLECT_REF snapshot not available")
class NgliRealDataTest(unittest.TestCase):
    """Counts pinned to the 2026.10.16 snapshot (P02 acceptance)."""

    def setUp(self) -> None:
        assert _REAL_DATA is not None
        self.dictionary = parse_file(_REAL_DATA)

    def test_single_character_counts(self) -> None:
        self.assertEqual(len(self.dictionary.singles), 10_470)
        self.assertEqual(len({entry.hanzi for entry in self.dictionary.singles}), 9_166)

    def test_compound_counts(self) -> None:
        self.assertEqual(len(self.dictionary.compounds), 24_910)
        self.assertEqual(len({entry.hanzi for entry in self.dictionary.compounds}), 23_951)

    def test_weighted_rows_exclude_placeholders(self) -> None:
        self.assertEqual(sum(1 for entry in self.dictionary.entries if entry.weight), 309)
