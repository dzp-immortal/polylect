"""Tests for the frequency-source contract (P17)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from scripts.frequency import (
    QUOTAS,
    build_document,
    verify_lexicon,
    verify_quota_arithmetic,
    verify_separation,
    verify_wordlist,
    write,
)


class QuotaTest(unittest.TestCase):
    def test_quotas_match_ps7(self) -> None:
        self.assertEqual(QUOTAS, {"high_frequency": 50, "scenario": 30, "phonological": 20})

    def test_quota_arithmetic_is_valid(self) -> None:
        self.assertEqual(verify_quota_arithmetic(), [])


class DocumentTest(unittest.TestCase):
    text: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = build_document()

    def test_states_that_ranks_stay_null(self) -> None:
        self.assertIn("frequency_rank", self.text)
        self.assertIn("null", self.text)

    def test_rejects_ngli_weight_as_primary(self) -> None:
        self.assertIn("rejected as primary", self.text)

    def test_names_licences_and_status(self) -> None:
        self.assertIn("GPL-3.0", self.text)
        self.assertIn("unstated", self.text)
        self.assertIn("pending acquisition", self.text)

    def test_lists_all_three_quotas(self) -> None:
        for key in QUOTAS:
            self.assertIn(str(QUOTAS[key]), self.text)

    def test_writes_deterministically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.md"
            second = Path(directory) / "b.md"
            write(first)
            write(second)
            self.assertEqual(first.read_bytes(), second.read_bytes())


class WordlistRankTest(unittest.TestCase):
    def test_null_rank_passes(self) -> None:
        document = {"entries": [{"id": "w0001", "frequency_rank": None}]}
        self.assertEqual(verify_wordlist(document), [])

    def test_rank_without_source_fails(self) -> None:
        document = {"entries": [{"id": "w0001", "frequency_rank": 3}]}
        self.assertTrue(verify_wordlist(document))

    def test_source_without_rank_fails(self) -> None:
        document = {"entries": [{"id": "w0001", "frequency_source": "x"}]}
        self.assertTrue(verify_wordlist(document))

    def test_rank_with_source_passes(self) -> None:
        document = {
            "entries": [{"id": "w0001", "frequency_rank": 3, "frequency_source": "book"}]
        }
        self.assertEqual(verify_wordlist(document), [])


class LexiconTest(unittest.TestCase):
    def _item(self, index: int, hanzi: str) -> dict[str, object]:
        return {"id": f"lex{index:04d}", "hanzi": hanzi, "items": ["w0001"]}

    def test_empty_lexicon_is_not_an_error_yet(self) -> None:
        self.assertEqual(verify_lexicon({"items": []}), [])

    def test_size_bounds(self) -> None:
        too_few = {"items": [self._item(i, "上下") for i in range(10)]}
        self.assertTrue(verify_lexicon(too_few))

    def test_single_syllable_ratio(self) -> None:
        items = [self._item(i, "上") for i in range(100)]
        errors = verify_lexicon({"items": items})
        self.assertTrue(any("single-syllable" in error for error in errors))

    def test_items_are_required(self) -> None:
        items = [{"id": f"lex{i:04d}", "hanzi": "上下", "items": []} for i in range(200)]
        self.assertTrue(verify_lexicon({"items": items}))

    def test_separation(self) -> None:
        lexicon = {"items": [{"id": "lex0001"}]}
        diagnostic = {"items": [{"id": "lex0001"}]}
        self.assertTrue(verify_separation(lexicon, diagnostic))
        self.assertEqual(verify_separation(lexicon, {"items": [{"id": "w0001"}]}), [])

    def test_missing_files_are_not_errors(self) -> None:
        self.assertEqual(verify_separation(None, None), [])


if __name__ == "__main__":
    unittest.main()
