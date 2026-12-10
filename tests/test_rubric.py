"""Tests for the scenario rubrics and their 0-3 exemplars (P19).

PR17 / LC6: weights sum to 1.0 (0.4 / 0.3 / 0.2 / 0.1); every dimension
has four levels with a descriptor and at least one exemplar per level;
intelligibility (what a listener actually recovered) and
comprehensibility (how effortful it sounded) are separate fields and
never merge into one score; can-do uses the short-board rule.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from scripts.rubric import (
    DIMENSIONS,
    LEVELS,
    WEIGHTS,
    build_from_reference,
    validate,
    write,
)

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


class WeightTest(unittest.TestCase):
    def test_weights_sum_to_one(self) -> None:
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1.0)

    def test_weights_match_the_spec(self) -> None:
        self.assertEqual(WEIGHTS["task_completion"], 0.4)
        self.assertEqual(WEIGHTS["production_intelligibility"], 0.3)
        self.assertEqual(WEIGHTS["fluency"], 0.2)
        self.assertEqual(WEIGHTS["politeness"], 0.1)

    def test_spec_dimensions_are_exactly_four(self) -> None:
        self.assertEqual(set(DIMENSIONS), set(WEIGHTS))


class BuildTest(unittest.TestCase):
    def test_six_rubrics(self) -> None:
        result = build_from_reference()
        self.assertEqual(len(result["rubrics"]), 6)

    def test_each_rubric_matches_its_scenario(self) -> None:
        result = build_from_reference()
        scenarios = _load(DATA / "scenarios.yaml")
        mapping = {scenario["id"]: scenario for scenario in scenarios["scenarios"]}
        for rubric in result["rubrics"]:
            scenario = mapping[rubric["scenario"]]
            names = {dimension["name"] for dimension in rubric["dimensions"]}
            expected = {item["dimension"] for item in scenario["rubric"]}
            self.assertEqual(names, expected, rubric["id"])
            weights = {item["name"]: item["weight"] for item in rubric["dimensions"]}
            declared = {item["dimension"]: item["weight"] for item in scenario["rubric"]}
            self.assertEqual(weights, declared, rubric["id"])

    def test_every_dimension_has_four_levels(self) -> None:
        result = build_from_reference()
        for rubric in result["rubrics"]:
            for dimension in rubric["dimensions"]:
                levels = [entry["level"] for entry in dimension["levels"]]
                self.assertEqual(levels, list(LEVELS), (rubric["id"], dimension["name"]))
                for entry in dimension["levels"]:
                    self.assertTrue(entry["descriptor"], (rubric["id"], dimension["name"]))

    def test_every_level_has_an_exemplar(self) -> None:
        result = build_from_reference()
        for rubric in result["rubrics"]:
            exemplars = rubric["exemplars"]
            covered = {entry["level"] for entry in exemplars}
            self.assertEqual(covered, set(LEVELS), rubric["id"])
            for entry in exemplars:
                self.assertTrue(entry["text"], rubric["id"])
                self.assertEqual(entry["kind"], "text")

    def test_test_conditions_are_declared(self) -> None:
        result = build_from_reference()
        for rubric in result["rubrics"]:
            conditions = rubric["conditions"]
            for key in (
                "speaker_familiarity",
                "speech_rate",
                "max_replays",
                "preparation_ms",
                "support_visible",
            ):
                self.assertIn(key, conditions, rubric["id"])
            self.assertFalse(conditions["support_visible"])
            self.assertEqual(conditions["max_replays"], 1)

    def test_intelligibility_and_comprehensibility_are_split(self) -> None:
        result = build_from_reference()
        for rubric in result["rubrics"]:
            separation = rubric["separation"]
            self.assertIn("intelligibility", separation)
            self.assertIn("comprehensibility", separation)
            self.assertNotEqual(
                separation["intelligibility"], separation["comprehensibility"]
            )
            self.assertIn("comprehensibility_scale", rubric)
            self.assertEqual(len(rubric["comprehensibility_scale"]), 4)
            scale = [item["level"] for item in rubric["comprehensibility_scale"]]
            self.assertEqual(scale, list(LEVELS))

    def test_short_board_rule_is_declared(self) -> None:
        result = build_from_reference()
        for rubric in result["rubrics"]:
            rule = rubric["can_do_rule"]
            self.assertEqual(rule["kind"], "short_board")
            self.assertEqual(rule["must_pass"], "task_completion")
            self.assertTrue(rule["note"])


class ValidateTest(unittest.TestCase):
    def test_clean_document_passes(self) -> None:
        result = build_from_reference()
        scenarios = _load(DATA / "scenarios.yaml")
        self.assertEqual(validate(result, scenarios), [])

    def test_bad_weight_sum_is_rejected(self) -> None:
        result = build_from_reference()
        result["rubrics"][0]["dimensions"][0]["weight"] = 0.5
        errors = validate(result, _load(DATA / "scenarios.yaml"))
        self.assertTrue(any("weight" in error for error in errors))

    def test_missing_level_is_rejected(self) -> None:
        result = build_from_reference()
        result["rubrics"][0]["dimensions"][0]["levels"].pop()
        errors = validate(result, _load(DATA / "scenarios.yaml"))
        self.assertTrue(any("level" in error for error in errors))

    def test_missing_exemplar_is_rejected(self) -> None:
        result = build_from_reference()
        result["rubrics"][0]["exemplars"].pop()
        errors = validate(result, _load(DATA / "scenarios.yaml"))
        self.assertTrue(any("exemplar" in error for error in errors))

    def test_scenario_weight_mismatch_is_rejected(self) -> None:
        result = build_from_reference()
        scenarios = _load(DATA / "scenarios.yaml")
        scenarios["scenarios"][0]["rubric"][0]["weight"] = 0.5
        errors = validate(result, scenarios)
        self.assertTrue(any("scenario" in error for error in errors))


class WriteTest(unittest.TestCase):
    def test_round_trip(self) -> None:
        result = build_from_reference()
        with self.subTest("serialisable"):
            self.assertIn("rubrics", result)
        with self.subTest("sorted"), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rubrics.yaml"
            write(result, path)
            first = path.read_text(encoding="utf-8")
            write(result, path)
            self.assertEqual(first, path.read_text(encoding="utf-8"))
            self.assertEqual(_load(path)["rubrics"], result["rubrics"])


if __name__ == "__main__":
    unittest.main()
