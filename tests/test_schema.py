"""Tests for the item schema contract (P12).

The schema file is a human-facing contract (docs/09-plan.md §1.2): it
must parse, carry every required field, and its 13-item checklist must
line up with the validator in ``entry.py``. ``entry.py`` deliberately
does not read it at runtime.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.entry import CHECKS

SCHEMA = (
    Path(__file__).resolve().parents[1]
    / "packs"
    / "shanghainese"
    / "data"
    / "schema"
    / "item.yaml"
)

REQUIRED_FIELDS = {
    "id",
    "hanzi",
    "hanzi_trad",
    "roman",
    "ipa",
    "tone_class8",
    "tone5",
    "reading_type",
    "structure",
    "span",
    "variants",
    "skills",
    "audio",
    "duration",
    "notes",
}


class SchemaTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))

    def test_parses_and_has_items(self) -> None:
        self.assertIsInstance(self.document, dict)
        self.assertEqual(self.document["schema_version"], 2)
        self.assertGreaterEqual(len(self.document["items"]), 2)

    def test_every_item_has_the_required_fields(self) -> None:
        for item in self.document["items"]:
            self.assertFalse(REQUIRED_FIELDS - set(item), item.get("id"))

    def test_ids_use_the_w0001_form(self) -> None:
        for item in self.document["items"]:
            self.assertRegex(item["id"], r"^w\d{4}$")

    def test_compound_example_carries_syllables(self) -> None:
        compound = next(item for item in self.document["items"] if item["structure"] == "compound")
        self.assertEqual(len(compound["syllables"]), len(compound["hanzi"]))
        for syllable in compound["syllables"]:
            self.assertEqual(
                {"hanzi", "roman", "initial", "final", "tone_class8"} - set(syllable),
                set(),
            )

    def test_syllable_example_is_one_character(self) -> None:
        syllable = next(item for item in self.document["items"] if item["structure"] == "syllable")
        self.assertEqual(len(syllable["hanzi"]), 1)

    def test_checklist_has_thirteen_items(self) -> None:
        text = SCHEMA.read_text(encoding="utf-8")
        checklist = [line for line in text.splitlines() if line.startswith("# [ ]")]
        self.assertEqual(len(checklist), 13)

    def test_checklist_matches_the_validator(self) -> None:
        self.assertEqual(len(CHECKS), 13)
        text = SCHEMA.read_text(encoding="utf-8")
        # Spot-check that the contract and the code agree on the key rules.
        expectations = {
            "id 唯一": "id unique",
            "structure": "structure in {syllable, compound}",
            "tone_class8": "tone_class8 values valid",
            "template_id": "template_id resolves with matching curve length",
            "variants": "variants <= 3",
            "skills": "skills non-empty and namespaced",
            "syllables": "compound syllables match hanzi",
        }
        for needle, check in expectations.items():
            self.assertIn(needle, text)
            self.assertIn(check, CHECKS)


if __name__ == "__main__":
    unittest.main()
