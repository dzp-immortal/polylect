"""Tests for the skill registry and baseline task contract (P18)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts.skills import (
    MAX_SKILLS,
    MIN_SKILLS,
    baseline_tasks,
    build,
    build_skills,
    validate,
    write,
)

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"
WORDLIST = DATA / "wordlist.yaml"
SCENARIOS = DATA / "scenarios.yaml"


def _wordlist() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(WORDLIST.read_text(encoding="utf-8"))
    return data


def _scenarios() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(SCENARIOS.read_text(encoding="utf-8"))
    return data


class SkillRegistryTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    skills: ClassVar[list[dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build(_wordlist())
        cls.skills = cls.document["skills"]

    def test_pronunciation_count_is_in_range(self) -> None:
        count = sum(1 for skill in self.skills if skill["layer"] == "pronunciation")
        self.assertGreaterEqual(count, MIN_SKILLS)
        self.assertLessEqual(count, MAX_SKILLS)

    def test_ids_are_unique(self) -> None:
        ids = [skill["id"] for skill in self.skills]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_skill_has_layer_and_evidence_kind(self) -> None:
        for skill in self.skills:
            self.assertIn(skill["layer"], {"pronunciation", "lexical", "construction", "pragmatic"})
            self.assertIn(
                skill["evidence_kind"],
                {"acoustic", "lexical", "construction", "receptive", "pragmatic"},
            )
            self.assertTrue(skill["label"])

    def test_prerequisites_exist_and_are_acyclic(self) -> None:
        ids = {skill["id"] for skill in self.skills}
        for skill in self.skills:
            for prerequisite in skill["prerequisites"]:
                self.assertIn(prerequisite, ids)
        self.assertEqual(cycle_ids(self.skills), [])

    def test_every_wordlist_skill_resolves(self) -> None:
        ids = {skill["id"] for skill in self.skills}
        for entry in _wordlist()["entries"]:
            for skill in entry["skills"]:
                self.assertIn(skill, ids, f"{entry['id']} uses unknown skill {skill}")

    def test_kind_buckets_match_the_design(self) -> None:
        kinds: dict[str, int] = {}
        for skill in self.skills:
            kinds[skill["kind"]] = kinds.get(skill["kind"], 0) + 1
        self.assertEqual(kinds["tone"], 15)
        self.assertEqual(kinds["perception"], 5)
        self.assertEqual(kinds["tone-class"], 8)
        self.assertEqual(kinds["entering"], 2)
        self.assertEqual(kinds["voicing"], 5)
        self.assertEqual(kinds["final"], 8)
        self.assertEqual(kinds["rhythm"], 2)
        self.assertEqual(kinds["structure"], 2)

    def test_document_is_valid(self) -> None:
        self.assertEqual(validate(self.document, _wordlist()), [])

    def test_write_round_trips_deterministically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.yaml"
            second = Path(directory) / "b.yaml"
            write(self.document, first)
            write(self.document, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())


class BaselineTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = build(_wordlist(), _scenarios())

    def test_baseline_targets_resolve(self) -> None:
        entry_ids = {entry["id"] for entry in _wordlist()["entries"]}
        scenario_ids = {scenario["id"] for scenario in _scenarios()["scenarios"]}
        skill_ids = {skill["id"] for skill in self.document["skills"]}
        for task in self.document["baseline"]:
            self.assertIn(task["target"], entry_ids | scenario_ids, task["id"])
            for skill in task["skills"]:
                self.assertIn(skill, skill_ids, task["id"])

    def test_baseline_is_placement_test_only(self) -> None:
        for task in self.document["baseline"]:
            self.assertEqual(task["purpose"], "placement")
            self.assertEqual(task["mode"], "test")

    def test_baseline_has_no_profile_or_prior_fields(self) -> None:
        forbidden = {"profile", "age", "native_language", "error_prior", "l1"}
        for task in self.document["baseline"]:
            self.assertTrue(forbidden.isdisjoint(task), task["id"])

    def test_baseline_covers_perception_production_and_word_retrieval(self) -> None:
        families = {task["family"] for task in self.document["baseline"]}
        self.assertTrue({"perception", "production", "word"} <= families)

    def test_baseline_covers_comprehension_and_repair(self) -> None:
        # PR25 asks for scenario comprehension and repair baselines; they
        # can only exist once the scenario data does (P19).
        families = {task["family"] for task in self.document["baseline"]}
        self.assertTrue({"comprehension", "repair"} <= families)
        scenarios = {
            task["target"]
            for task in self.document["baseline"]
            if task["family"] == "comprehension"
        }
        self.assertEqual(len(scenarios), len(_scenarios()["scenarios"]))

    def test_baseline_items_resolve_inside_their_scenario(self) -> None:
        # A comprehension task must point at that scenario's question ids,
        # and a repair task at its strategies or response branches.
        scenarios = {scenario["id"]: scenario for scenario in _scenarios()["scenarios"]}
        for task in self.document["baseline"]:
            if "items" not in task:
                continue
            scenario = scenarios[task["scenario"]]
            pack = scenario["input_pack"]
            allowed = set(pack["comprehension_questions"]) | set(pack["repair_strategies"])
            allowed |= {branch["id"] for branch in scenario["branches"]}
            for item in task["items"]:
                self.assertIn(item, allowed, task["id"])

    def test_baseline_helpers_agree_with_document(self) -> None:
        tasks = baseline_tasks(_wordlist(), _scenarios())
        self.assertEqual(tasks, self.document["baseline"])


class ValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.wordlist = _wordlist()
        self.document = build(self.wordlist, _scenarios())

    def test_duplicate_id_is_caught(self) -> None:
        self.document["skills"].append(dict(self.document["skills"][0]))
        self.assertTrue(validate(self.document, self.wordlist))

    def test_missing_prerequisite_is_caught(self) -> None:
        self.document["skills"][0]["prerequisites"] = ["tone:Missing:single"]
        self.assertTrue(validate(self.document, self.wordlist))

    def test_cycle_is_caught(self) -> None:
        by_id = {skill["id"]: skill for skill in self.document["skills"]}
        by_id["tone:YinPing:single"]["prerequisites"] = ["tone:YinPing:first"]
        self.assertTrue(validate(self.document, self.wordlist))

    def test_unknown_wordlist_skill_is_caught(self) -> None:
        wordlist = {
            "entries": [
                {"id": "w0001", "skills": ["tone:NoSuch:single"], "structure": "syllable"}
            ]
        }
        self.assertTrue(validate(self.document, wordlist))

    def test_unknown_baseline_target_is_caught(self) -> None:
        self.document["baseline"][0]["target"] = "w9999"
        self.assertTrue(validate(self.document, self.wordlist))

    def test_unknown_baseline_skill_is_caught(self) -> None:
        self.document["baseline"][0]["skills"] = ["tone:NoSuch:single"]
        self.assertTrue(validate(self.document, self.wordlist))

    def test_profile_field_is_caught(self) -> None:
        self.document["baseline"][0]["profile"] = {"age": 20}
        self.assertTrue(validate(self.document, self.wordlist))


class CycleTest(unittest.TestCase):
    def test_self_cycle_is_detected(self) -> None:
        skills = [
            {
                "id": "a",
                "layer": "pronunciation",
                "kind": "tone",
                "label": "a",
                "prerequisites": ["a"],
                "evidence_kind": "acoustic",
            }
        ]
        self.assertEqual(cycle_ids(skills), ["a"])

    def test_two_node_cycle_is_detected(self) -> None:
        skills = [
            {
                "id": "a",
                "layer": "pronunciation",
                "kind": "tone",
                "label": "a",
                "prerequisites": ["b"],
                "evidence_kind": "acoustic",
            },
            {
                "id": "b",
                "layer": "pronunciation",
                "kind": "tone",
                "label": "b",
                "prerequisites": ["a"],
                "evidence_kind": "acoustic",
            },
        ]
        self.assertEqual(sorted(cycle_ids(skills)), ["a", "b"])


def cycle_ids(skills: list[dict[str, Any]]) -> list[str]:
    """Return ids that take part in a prerequisite cycle."""
    graph = {skill["id"]: list(skill.get("prerequisites", [])) for skill in skills}
    visiting, done = 1, 2
    state: dict[str, int] = {}
    found: set[str] = set()

    def visit(node: str, path: list[str]) -> None:
        if state.get(node) == done:
            return
        if state.get(node) == visiting:
            found.update(path[path.index(node):])
            return
        state[node] = visiting
        for next_node in graph.get(node, []):
            visit(next_node, [*path, node])
        state[node] = done

    for node in graph:
        visit(node, [])
    return sorted(found)


class SkillsBuilderTest(unittest.TestCase):
    def test_build_skills_is_pure(self) -> None:
        first = build_skills()
        second = build_skills()
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
