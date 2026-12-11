"""Teaching script and practice bank tests (P20, LC4, LC5)."""

from __future__ import annotations

import unittest

from scripts import practice, teaching


class TeachingScriptsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.document = teaching.build_teaching()

    def test_every_code_has_six_misconception_scripts(self) -> None:
        by_code: dict[str, int] = {}
        for script in self.document["scripts"]:
            if not script["is_positive"]:
                by_code[script["diagnosis"]] = by_code.get(script["diagnosis"], 0) + 1
        self.assertEqual(set(by_code), set(teaching.DIAGNOSIS_CODES))
        for code, count in by_code.items():
            self.assertEqual(count, 6, code)

    def test_every_code_has_a_positive_script(self) -> None:
        positives: dict[str, int] = {}
        for script in self.document["scripts"]:
            if script["is_positive"]:
                positives[script["diagnosis"]] = positives.get(script["diagnosis"], 0) + 1
        self.assertEqual(set(positives), set(teaching.DIAGNOSIS_CODES))
        self.assertTrue(all(count >= 1 for count in positives.values()))

    def test_scripts_carry_the_full_contract(self) -> None:
        for script in self.document["scripts"]:
            self.assertTrue(script["confirm"])
            self.assertTrue(script["explain"])
            self.assertTrue(script["cue"])
            self.assertTrue(script["check"])
            self.assertTrue(script["action"])
            self.assertTrue(script["next_exercise"])
            if not script["is_positive"]:
                self.assertTrue(script["misconception"])

    def test_scripts_do_not_promise_guaranteed_learning(self) -> None:
        forbidden = ("保证学会", "一定能", "包会")
        for script in self.document["scripts"]:
            text = " ".join(
                str(script.get(field) or "")
                for field in ("confirm", "explain", "cue", "action")
            )
            for phrase in forbidden:
                self.assertNotIn(phrase, text, script["id"])

    def test_validation_catches_a_missing_positive_script(self) -> None:
        document = {
            "schema_version": 1,
            "scripts": [
                script
                for script in self.document["scripts"]
                if script["diagnosis"] != "VoicingWrong" or not script["is_positive"]
            ],
        }
        errors = teaching.validate_teaching(document)
        self.assertTrue(any("VoicingWrong" in error for error in errors))

    def test_scripts_have_unique_ids(self) -> None:
        ids = [script["id"] for script in self.document["scripts"]]
        self.assertEqual(len(ids), len(set(ids)))


class PracticeBankTest(unittest.TestCase):
    def setUp(self) -> None:
        self.document = practice.build()
        self.items = self.document["items"]

    def test_every_code_has_three_templates(self) -> None:
        by_code: dict[str, int] = {}
        for item in self.items:
            for code in item["diagnosis_codes"]:
                by_code[code] = by_code.get(code, 0) + 1
        for code in practice.DIAGNOSIS_CODES:
            self.assertGreaterEqual(by_code.get(code, 0), 3, code)

    def test_every_item_links_a_feedback_script(self) -> None:
        scripts = {script["id"] for script in teaching.build_teaching()["scripts"]}
        for item in self.items:
            self.assertIn(item["feedback_script_id"], scripts)

    def test_every_item_has_a_target(self) -> None:
        for item in self.items:
            self.assertIsNotNone(item["target"], item["id"])

    def test_every_item_has_a_success_criterion(self) -> None:
        for item in self.items:
            self.assertTrue(item["success_criterion"].strip(), item["id"])

    def test_active_skill_quota_is_three_carriers_and_difficulties(self) -> None:
        by_skill: dict[str, dict[str, set[object]]] = {}
        for item in self.items:
            for skill in item["skill_ids"]:
                entry = by_skill.setdefault(skill, {"carrier": set(), "difficulty": set()})
                entry["carrier"].add(item["carrier"])
                entry["difficulty"].add(item["difficulty"])
        for skill, entry in by_skill.items():
            self.assertGreaterEqual(len(entry["carrier"]), 3, skill)
            self.assertGreaterEqual(len(entry["difficulty"]), 3, skill)

    def test_practice_items_do_not_introduce_new_diagnosis_codes(self) -> None:
        for item in self.items:
            for code in item["diagnosis_codes"]:
                self.assertIn(code, practice.DIAGNOSIS_CODES, item["id"])

    def test_validation_passes_on_the_generated_bank(self) -> None:
        self.assertEqual(practice.validate(self.document), [])


if __name__ == "__main__":
    unittest.main()
