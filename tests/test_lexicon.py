"""Tests for the teaching lexicon and diagnostic set (P14)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.lexicon import (
    build,
    build_diagnostic,
    build_from_reference,
    build_links,
    validate,
    validate_diagnostic,
    validate_links,
    write,
)

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"
MONO_LIMIT = 100
MONO_OK = 80


def _word(
    word_id: str, hanzi: str, items: list[str], scenario: str = "sc0001"
) -> dict[str, Any]:
    return {
        "word_id": word_id,
        "hanzi": hanzi,
        "gloss": "测试词",
        "pos": "noun",
        "items": items,
        "frequency_rank": None,
        "frequency_source": None,
        "scenarios": [scenario],
        "audio": None,
        "notes": None,
    }


def _document(*words: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_by": "scripts/lexicon.py",
        "source": {"frequency": "null", "selection": "test"},
        "entries": list(words),
        "summary": {"total": len(words), "mono_syllable": 0, "items_resolved": 0,
                    "items_missing": []},
    }


class SizeTest(unittest.TestCase):
    def test_rejects_too_few(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 200)]
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_rejects_too_many(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 302)]
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_accepts_two_hundred(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        self.assertEqual(validate(_document(*words), {"w0001"}), [])


class SyllableRatioTest(unittest.TestCase):
    def test_monosyllable_ratio_above_forty_percent_fails(self) -> None:
        words = []
        for index in range(1, 201):
            hanzi = "山" if index <= MONO_LIMIT else "山水"
            words.append(_word(f"lex{index:04d}", hanzi, ["w0001"]))
        self.assertTrue(any("mono" in error for error in validate(_document(*words), {"w0001"})))

    def test_monosyllable_ratio_at_forty_percent_passes(self) -> None:
        words = []
        for index in range(1, 201):
            hanzi = "山" if index <= MONO_OK else "山水"
            words.append(_word(f"lex{index:04d}", hanzi, ["w0001"]))
        self.assertEqual(validate(_document(*words), {"w0001"}), [])


class ItemResolutionTest(unittest.TestCase):
    def test_unknown_item_fails(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w9999"]) for index in range(1, 201)]
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_empty_items_fail(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", []) for index in range(1, 201)]
        self.assertTrue(validate(_document(*words), {"w0001"}))


class RankTest(unittest.TestCase):
    def test_rank_without_source_fails(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["frequency_rank"] = 5
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_source_without_rank_fails(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["frequency_source"] = "book"
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_rank_and_source_together_pass(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["frequency_rank"] = 5
        words[0]["frequency_source"] = "book"
        self.assertEqual(validate(_document(*words), {"w0001"}), [])


class GlossAndPosTest(unittest.TestCase):
    def test_empty_gloss_fails(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["gloss"] = ""
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_bad_pos_fails(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["pos"] = "verbzilla"
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_word_id_shape_is_enforced(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["word_id"] = "word0001"
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_duplicate_word_ids_fail(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[1]["word_id"] = words[0]["word_id"]
        self.assertTrue(validate(_document(*words), {"w0001"}))

    def test_long_word_fails(self) -> None:
        words = [_word(f"lex{index:04d}", "山水", ["w0001"]) for index in range(1, 201)]
        words[0]["hanzi"] = "山水山水山"
        self.assertTrue(validate(_document(*words), {"w0001"}))


class LinksTest(unittest.TestCase):
    def _lexicon(self) -> dict[str, Any]:
        return _document(*[_word("lex0001", "山水", ["w0001"])])

    def test_links_cover_every_word(self) -> None:
        links = build_links(self._lexicon(), {"w0001": ["tone:YinPing:single"]})
        words = {link["word_id"] for link in links["links"]}
        self.assertEqual(words, {"lex0001"})

    def test_links_resolve_word_and_skill(self) -> None:
        links = build_links(self._lexicon(), {"w0001": ["tone:YinPing:single"]})
        self.assertEqual(
            validate_links(links, {"lex0001"}, {"tone:YinPing:single"}),
            [],
        )

    def test_unknown_skill_fails(self) -> None:
        links = build_links(self._lexicon(), {"w0001": ["tone:YinPing:single"]})
        links["links"][0]["skill_id"] = "tone:NoSuch:single"
        self.assertTrue(
            validate_links(links, {"lex0001"}, {"tone:YinPing:single"})
        )

    def test_relation_must_be_known(self) -> None:
        links = build_links(self._lexicon(), {"w0001": ["tone:YinPing:single"]})
        links["links"][0]["relation"] = "callback"
        self.assertTrue(
            validate_links(links, {"lex0001"}, {"tone:YinPing:single"})
        )

    def test_function_pointer_is_rejected(self) -> None:
        links = build_links(self._lexicon(), {"w0001": ["tone:YinPing:single"]})
        links["links"][0]["weight"] = "lambda x: x"
        self.assertTrue(
            validate_links(links, {"lex0001"}, {"tone:YinPing:single"})
        )


class DiagnosticTest(unittest.TestCase):
    def test_diagnostic_set_covers_all_six_layers(self) -> None:
        document = build_diagnostic(
            {
                "L1": ["a"],
                "L2": ["p"],
                "L3": ["YinPing"],
                "L4": ["YinPing-2"],
                "L5": ["YinPing"],
                "L6": ["voicing"],
            }
        )
        self.assertEqual(set(document["coverage"]), {"L1", "L2", "L3", "L4", "L5", "L6"})
        self.assertEqual(validate_diagnostic(document), [])

    def test_diagnostic_set_reports_missing(self) -> None:
        document = build_diagnostic(
            {"L1": ["a"], "L2": [], "L3": [], "L4": [], "L5": [], "L6": []}
        )
        errors = validate_diagnostic(document)
        self.assertTrue(errors)
        self.assertTrue(any("L2" in error for error in errors))


class BuildSmokeTest(unittest.TestCase):
    def test_build_from_real_wordlist_structure(self) -> None:
        wordlist = {
            "entries": [
                {
                    "id": "w0001",
                    "hanzi": "山",
                    "hanzi_trad": "山",
                    "tone5": "YinPing",
                    "skills": ["tone:YinPing:single"],
                    "covers": ["L1:a"],
                    "structure": "syllable",
                }
            ]
        }
        document = build({"wordlist": wordlist, "teaching": []})
        self.assertIn("entries", document)


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class RealDataTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    wordlist: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build_from_reference()
        cls.wordlist = yaml.safe_load((DATA / "wordlist.yaml").read_text(encoding="utf-8"))

    def test_size_is_in_range(self) -> None:
        self.assertGreaterEqual(len(self.document["entries"]), 200)
        self.assertLessEqual(len(self.document["entries"]), 300)

    def test_monosyllables_are_at_most_forty_percent(self) -> None:
        mono = sum(1 for entry in self.document["entries"] if len(entry["hanzi"]) == 1)
        self.assertLessEqual(mono / len(self.document["entries"]), 0.40)

    def test_all_items_resolve(self) -> None:
        ids = {entry["id"] for entry in self.wordlist["entries"]}
        for entry in self.document["entries"]:
            self.assertTrue(entry["items"])
            for item in entry["items"]:
                self.assertIn(item, ids)

    def test_quota_classes_are_reported(self) -> None:
        summary = self.document["summary"]
        self.assertIn("quota", summary)
        for key in ("high_frequency", "scenario", "phonological"):
            self.assertIn(key, summary["quota"]["counts"])
            self.assertIn(key, summary["quota"]["percent"])
        self.assertIn("targets", summary["quota"])

    def test_diagnostic_set_is_a_separate_report(self) -> None:
        diagnostic = self.document["diagnostic_set"]
        self.assertIn("coverage", diagnostic)
        self.assertIn("missing", diagnostic)
        # PS7 allows the two tables to reuse entries; quotas are counted
        # separately, so the diagnostic set must still report its own coverage.
        self.assertEqual(diagnostic["missing"], {layer: [] for layer in diagnostic["missing"]})

    def test_links_resolve(self) -> None:
        skills = {
            skill["id"]
            for skill in yaml.safe_load((DATA / "skills.yaml").read_text(encoding="utf-8"))[
                "skills"
            ]
        }
        words = {entry["word_id"] for entry in self.document["entries"]}
        self.assertEqual(validate_links(self.document["links"], words, skills), [])


class WriteTest(unittest.TestCase):
    def test_write_is_deterministic(self) -> None:
        document = _document(*[_word("lex0001", "山", ["w0001"])])
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.yaml"
            second = Path(directory) / "b.yaml"
            write(document, first)
            write(document, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())


if __name__ == "__main__":
    unittest.main()
