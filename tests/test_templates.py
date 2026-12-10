"""Tests for template generation (P07)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.templates import OUTPUT, build, validate, write


class TemplateContentTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    by_id: ClassVar[dict[str, dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build()
        cls.by_id = {template["id"]: template for template in cls.document["templates"]}

    def test_25_templates(self) -> None:
        self.assertEqual(len(self.document["templates"]), 25)
        self.assertEqual(len(self.by_id), 25)

    def test_ids_follow_the_contract(self) -> None:
        for template in self.document["templates"]:
            self.assertEqual(template["id"], f"{template['tone5']}-{template['n']}")

    def test_every_length_is_present(self) -> None:
        lengths = sorted({template["n"] for template in self.document["templates"]})
        self.assertEqual(lengths, [1, 2, 3, 4, 5])

    def test_single_templates_come_from_inventory(self) -> None:
        expected = {
            "YinPing": [[5, 3]],
            "YinQu": [[3, 4]],
            "YangQu": [[2, 3]],
            "YinRu": [[5, 5]],
            "YangRu": [[1, 2]],
        }
        for tone5, curve in expected.items():
            template = self.by_id[f"{tone5}-1"]
            self.assertEqual(template["variants"][0]["curve"], curve)
            self.assertIsNone(template["shape"])

    def test_weights_sum_to_one(self) -> None:
        for template in self.document["templates"]:
            total = sum(variant["weight"] for variant in template["variants"])
            total += template.get("unresolved", 0.0)
            self.assertAlmostEqual(total, 1.0, places=6, msg=template["id"])

    def test_yangru_four_matches_the_sandhi_table(self) -> None:
        template = self.by_id["YangRu-4"]
        self.assertEqual(len(template["variants"]), 2)
        self.assertEqual([variant["weight"] for variant in template["variants"]], [0.59, 0.23])
        self.assertEqual(template["unresolved"], 0.18)

    def test_pitch_curves_have_length_2n(self) -> None:
        for template in self.document["templates"]:
            for field in ("median", "p05", "p95"):
                self.assertEqual(len(template[field]), 2 * template["n"], template["id"])
                self.assertTrue(all(isinstance(value, float) for value in template[field]))

    def test_pitch_curve_mapping_is_recorded(self) -> None:
        self.assertIn("mapping_source", self.document)
        self.assertIn("(level - 3) * 3", self.document["mapping_source"])
        self.assertIn("temporary", self.document["mapping_source"])

    def test_yinping_single_median_matches_the_mapping(self) -> None:
        template = self.by_id["YinPing-1"]
        self.assertEqual(template["median"], [6.0, 0.0])
        self.assertEqual(template["p05"], [3.5, -2.5])
        self.assertEqual(template["p95"], [8.5, 2.5])

    def test_literature_source_has_zero_speakers(self) -> None:
        for template in self.document["templates"]:
            self.assertEqual(template["source"], "literature")
            self.assertEqual(template["n_speakers"], 0)

    def test_document_is_valid(self) -> None:
        self.assertEqual(validate(self.document), [])


class TemplateValidationTest(unittest.TestCase):
    def test_bad_count_is_caught(self) -> None:
        broken = build()
        broken["templates"].pop()
        self.assertTrue(validate(broken))

    def test_bad_weight_is_caught(self) -> None:
        broken = build()
        broken["templates"][0]["variants"][0]["weight"] = 0.5
        self.assertTrue(any("weights" in error for error in validate(broken)))

    def test_missing_provenance_is_caught(self) -> None:
        broken = build()
        broken["templates"][0]["variants"][0]["provenance"] = ""
        self.assertTrue(any("provenance" in error for error in validate(broken)))

    def test_bad_shape_is_caught(self) -> None:
        broken = build()
        next(t for t in broken["templates"] if t["n"] > 1)["shape"] = None
        self.assertTrue(any("shape" in error for error in validate(broken)))


class TemplateDeterminismTest(unittest.TestCase):
    def test_two_builds_are_identical(self) -> None:
        self.assertEqual(build(), build())

    def test_written_files_are_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.yaml"
            second = Path(directory) / "b.yaml"
            write(build(), first)
            write(build(), second)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_committed_file_matches_the_generator(self) -> None:
        committed = yaml.safe_load(OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual(committed, build())

    def test_yaml_round_trip_preserves_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "templates.yaml"
            write(build(), path)
            loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded, build())


if __name__ == "__main__":
    unittest.main()
