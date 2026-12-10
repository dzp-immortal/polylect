"""Tests for content admission (P11)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.entry import (
    CHECKS,
    Context,
    EntryError,
    load_context,
    validate_document,
)
from scripts.ngli import Dictionary, Entry
from scripts.templates import build as build_templates


def _dictionary() -> Dictionary:
    entries = [
        Entry("阿", "a", None, 1),
        Entry("八", "paq", None, 2),
        Entry("茶", "zo", None, 3),
        Entry("多", "tu", None, 4),
        Entry("上", "zaon", None, 5),
        Entry("海", "he", None, 6),
        Entry("行", "ghaon", None, 7),
        Entry("行", "yin", None, 8),
    ]
    return Dictionary(tuple(entries))


def _template_doc() -> dict[str, Any]:
    return {"templates": build_templates()["templates"]}


def _context(skills: set[str] | None = None) -> Context:
    return Context(
        dictionary=_dictionary(),
        templates={item["id"]: item for item in _template_doc()["templates"]},
        skills=skills,
    )


def _single(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": "w0001",
        "hanzi": "阿",
        "hanzi_trad": "阿",
        "roman": {"scheme": "wugniu", "text": "a"},
        "ipa": [],
        "tone_class8": ["YinPing"],
        "tone5": "YinPing",
        "reading_type": "colloquial",
        "structure": "syllable",
        "span": {"range": [0, 1], "template_id": "YinPing-1"},
        "variants": [],
        "skills": ["tone:YinPing:single"],
        "audio": {"demo": None, "hvpt": []},
        "duration": None,
        "weight": None,
        "weight_unit": None,
        "covers": ["L1:a", "L5:YinPing"],
        "notes": None,
    }
    entry.update(overrides)
    return entry


def _compound() -> dict[str, Any]:
    return {
        "id": "w0002",
        "hanzi": "上海",
        "hanzi_trad": "上海",
        "roman": {"scheme": "wugniu", "text": "zaon he"},
        "ipa": [],
        "tone_class8": ["YangQu", "YinQu"],
        "tone5": "YangQu",
        "reading_type": "colloquial",
        "structure": "compound",
        "span": {"range": [0, 2], "template_id": "YangQu-2"},
        "variants": [],
        "skills": ["tone:YangQu:first", "structure:compound"],
        "audio": {"demo": None, "hvpt": []},
        "duration": None,
        "weight": None,
        "weight_unit": None,
        "covers": ["L1:aon", "L1:e", "L4:YangQu-2", "L3:YangQu"],
        "syllables": [
            {
                "hanzi": "上", "roman": "zaon", "initial": "z",
                "final": "aon", "tone_class8": "YangQu",
            },
            {
                "hanzi": "海", "roman": "he", "initial": "h",
                "final": "e", "tone_class8": "YinQu",
            },
        ],
        "notes": None,
    }


def _document(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"schema_version": 1, "entries": list(entries) or [_single()]}


class GoodEntryTest(unittest.TestCase):
    def test_single_entry_passes(self) -> None:
        context = _context()
        self.assertEqual(validate_document(_document(_single()), context), [])

    def test_compound_entry_passes(self) -> None:
        context = _context()
        self.assertEqual(validate_document(_document(_compound()), context), [])


class RejectsSixWaysTest(unittest.TestCase):
    """One bad sample per admission step; the error names the step."""

    context: ClassVar[Context]

    @classmethod
    def setUpClass(cls) -> None:
        cls.context = _context()

    def _errors(self, entry: dict[str, Any]) -> list[EntryError]:
        return validate_document(_document(entry), self.context)

    def test_step1_missing_ngli_reading(self) -> None:
        errors = self._errors(_single(hanzi_trad="囧", hanzi="囧"))
        self.assertTrue(any(error.step == "step 1" for error in errors))

    def test_step2_bad_structure(self) -> None:
        errors = self._errors(_single(structure="phrase"))
        self.assertTrue(any(error.step == "step 2" for error in errors))

    def test_step3_no_coverage_slot(self) -> None:
        errors = self._errors(_single(covers=[]))
        self.assertTrue(any(error.step == "step 3" for error in errors))

    def test_step4_unresolvable_template(self) -> None:
        entry = _single(span={"range": [0, 1], "template_id": "Nope-1"})
        errors = self._errors(entry)
        self.assertTrue(any(error.step == "step 4" for error in errors))

    def test_step5_no_skills(self) -> None:
        errors = self._errors(_single(skills=[]))
        self.assertTrue(any(error.step == "step 5" for error in errors))

    def test_step6_variant_without_provenance(self) -> None:
        entry = _single(variants=[{"curve": [[5, 3]], "weight": 1.0, "provenance": ""}])
        errors = self._errors(entry)
        self.assertTrue(any(error.step == "step 6" for error in errors))

    def test_missing_reading_reports_step_in_message(self) -> None:
        errors = self._errors(_single(hanzi_trad="囧", hanzi="囧"))
        self.assertIn("step 1", str(errors[0]))


class ChecksTest(unittest.TestCase):
    """The remaining checks are exercised through their error text."""

    context: ClassVar[Context]

    @classmethod
    def setUpClass(cls) -> None:
        cls.context = _context()

    def _errors(self, entry: dict[str, Any]) -> list[EntryError]:
        return validate_document(_document(entry), self.context)

    def test_duplicate_ids(self) -> None:
        document = _document(_single(), _single())
        errors = validate_document(document, self.context)
        self.assertTrue(any(error.step == "check 1" for error in errors))

    def test_id_format(self) -> None:
        errors = self._errors(_single(id="entry-1"))
        self.assertTrue(any(error.step == "check 1" for error in errors))

    def test_syllable_with_multiple_characters(self) -> None:
        entry = _single(
            hanzi="阿八",
            hanzi_trad="阿八",
            span={"range": [0, 2], "template_id": "YinPing-1"},
        )
        errors = self._errors(entry)
        self.assertTrue(any(error.step == "check 4" for error in errors))

    def test_bad_span_range(self) -> None:
        errors = self._errors(_single(span={"range": [0, 2], "template_id": "YinPing-1"}))
        self.assertTrue(any(error.step == "check 5" for error in errors))

    def test_bad_tone_class(self) -> None:
        errors = self._errors(_single(tone_class8=["MiddlePing"], tone5="YinPing"))
        self.assertTrue(any(error.step == "check 6" for error in errors))

    def test_tone5_merge_mismatch(self) -> None:
        errors = self._errors(_single(tone_class8=["YinShang"], tone5="YinPing"))
        self.assertTrue(any(error.step == "check 7" for error in errors))

    def test_template_length_mismatch(self) -> None:
        errors = self._errors(_single(span={"range": [0, 1], "template_id": "YinPing-2"}))
        self.assertTrue(any(error.step == "check 8" for error in errors))

    def test_too_many_variants(self) -> None:
        variants = [
            {"curve": [[5, 3]], "weight": 0.25, "provenance": "x"},
        ] * 4
        errors = self._errors(_single(variants=variants))
        self.assertTrue(any(error.step == "check 9" for error in errors))

    def test_skill_format(self) -> None:
        errors = self._errors(_single(skills=["tone"]))
        self.assertTrue(any(error.step == "check 11" for error in errors))

    def test_skill_must_exist_when_registry_present(self) -> None:
        context = _context(skills={"tone:YinPing:single"})
        document = _document(_single(skills=["tone:Nope:single"]))
        errors = validate_document(document, context)
        self.assertTrue(any(error.step == "check 11" for error in errors))

    def test_unknown_layer(self) -> None:
        errors = self._errors(_single(covers=["L9:x"]))
        self.assertTrue(any(error.step == "check 12" for error in errors))

    def test_compound_syllable_count(self) -> None:
        entry = _compound()
        entry["syllables"] = entry["syllables"][:1]
        errors = self._errors(entry)
        self.assertTrue(any(error.step == "check 13" for error in errors))

    def test_compound_syllable_initial_mismatch(self) -> None:
        entry = _compound()
        entry["syllables"][0]["initial"] = "x"
        errors = self._errors(entry)
        self.assertTrue(any(error.step == "check 13" for error in errors))


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class RealWordlistTest(unittest.TestCase):
    context: ClassVar[Context]
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.context = load_context()
        path = (
            Path(__file__).resolve().parents[1]
            / "packs"
            / "shanghainese"
            / "data"
            / "wordlist.yaml"
        )
        cls.document = yaml.safe_load(path.read_text(encoding="utf-8"))

    def test_wordlist_passes(self) -> None:
        errors = validate_document(self.document, self.context)
        self.assertEqual([str(error) for error in errors], [])

    def test_teaching_entries_need_no_coverage_slot(self) -> None:
        teaching = [e for e in self.document["entries"] if e.get("origin") == "teaching"]
        self.assertTrue(teaching)
        errors = validate_document({"schema_version": 1, "entries": teaching}, self.context)
        self.assertEqual([str(error) for error in errors], [])

    def test_teaching_entry_without_word_id_fails(self) -> None:
        teaching = [e for e in self.document["entries"] if e.get("origin") == "teaching"][0]
        broken = dict(teaching)
        broken.pop("word_id")
        errors = validate_document({"schema_version": 1, "entries": [broken]}, self.context)
        self.assertTrue(any(error.step == "teaching" for error in errors))

    def test_every_entry_names_a_real_skill_when_registry_exists(self) -> None:
        if self.context.skills is None:
            self.skipTest("skills.yaml not generated yet")
        for entry in self.document["entries"]:
            for skill in entry["skills"]:
                self.assertIn(skill, self.context.skills)


class ContractTest(unittest.TestCase):
    def test_check_list_matches_the_spec(self) -> None:
        self.assertEqual(len(CHECKS), 13)
        self.assertEqual(len(set(CHECKS)), 13)


if __name__ == "__main__":
    unittest.main()
