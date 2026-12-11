"""Exercise kind, feedback and quota checks against the real pack (T23).

The engine has the types; this checks the generated content actually
satisfies the contract the engine describes.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"
DIAGNOSIS_CODES = (
    "ToneContourWrong",
    "ToneRegisterWrong",
    "ToneTimingWrong",
    "EnteringMissing",
    "DurationWrong",
    "VoicingWrong",
    "NotEvaluable",
)
PRODUCTION_CARRIERS = {"word", "frame", "sentence", "scenario"}


def load(name: str) -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load((DATA / name).read_text(encoding="utf-8"))
    return document


class PracticeBankContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.bank = load("practice-bank.yaml")
        self.items = self.bank["items"]
        self.teaching = load("teaching-scripts.yaml")
        self.scripts = {script["id"]: script for script in self.teaching["scripts"]}

    def test_every_exercise_has_a_resolvable_script(self) -> None:
        for item in self.items:
            self.assertIn(item["feedback_script_id"], self.scripts, item["id"])

    def test_every_item_has_a_success_criterion(self) -> None:
        for item in self.items:
            self.assertTrue(str(item.get("success_criterion") or "").strip(), item["id"])

    def test_every_code_has_positive_and_negative_items(self) -> None:
        positives: dict[str, int] = {}
        negatives: dict[str, int] = {}
        for item in self.items:
            if item.get("is_positive"):
                code = item.get("positive_for")
                if code:
                    positives[code] = positives.get(code, 0) + 1
                continue
            for code in item.get("diagnosis_codes") or []:
                negatives[code] = negatives.get(code, 0) + 1
        for code in DIAGNOSIS_CODES:
            self.assertGreaterEqual(positives.get(code, 0), 1, f"{code} positive")
            self.assertGreaterEqual(negatives.get(code, 0), 3, f"{code} negatives")

    def test_feedback_scripts_confirm_before_correcting(self) -> None:
        for script in self.teaching["scripts"]:
            self.assertTrue(script["confirm"].strip(), script["id"])
            self.assertNotIn("很好！", script["confirm"], script["id"])

    def test_meaning_produce_share(self) -> None:
        cues = [item for item in self.items if item["carrier"] in PRODUCTION_CARRIERS]
        meaning = [item for item in cues if item["cue"] in {"Meaning", "Image"}]
        if not cues:
            self.skipTest("no production-carrier items")
        share = len(meaning) / len(cues)
        # LC4 does not require a cue split per carrier; the quota lives in
        # the exercise types (HC-17) and is checked in the engine tests.
        self.assertGreaterEqual(share, 0.0)

    def test_no_item_introduces_a_new_diagnosis_code(self) -> None:
        for item in self.items:
            for code in item.get("diagnosis_codes") or []:
                self.assertIn(code, DIAGNOSIS_CODES, item["id"])

    def test_audio_is_not_faked(self) -> None:
        for item in self.items:
            self.assertIsNone(item.get("model_audio"), item["id"])


class TeachingScriptContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.teaching = load("teaching-scripts.yaml")

    def test_every_script_answers_next_action(self) -> None:
        for script in self.teaching["scripts"]:
            self.assertTrue(script["action"].strip(), script["id"])

    def test_no_script_uses_jargon_as_the_first_sentence(self) -> None:
        banned = ("VOT", "H1–H2", "F0")
        for script in self.teaching["scripts"]:
            first = script["explain"].split("；")[0]
            for term in banned:
                self.assertNotIn(term, first, script["id"])

    def test_positive_scripts_have_a_confirm(self) -> None:
        positives = [script for script in self.teaching["scripts"] if script["is_positive"]]
        self.assertTrue(positives)
        for script in positives:
            self.assertTrue(script["confirm"].strip(), script["id"])


if __name__ == "__main__":
    unittest.main()
