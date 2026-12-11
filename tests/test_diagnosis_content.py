"""Diagnosis table, remediation and script coverage against the real pack (T23d).

The engine tests cover the decision rules; this checks the shipped content
actually backs every code with the script and practice counts the spec
requires.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"
CODES = (
    "ToneContourWrong",
    "ToneRegisterWrong",
    "ToneTimingWrong",
    "EnteringMissing",
    "DurationWrong",
    "VoicingWrong",
    "NotEvaluable",
)
MIN_SCRIPTS = 3
MIN_TEMPLATES = 3


def load(name: str) -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load((DATA / name).read_text(encoding="utf-8"))
    return document


class DiagnosisContentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.teaching = load("teaching-scripts.yaml")["scripts"]
        self.practice = load("practice-bank.yaml")["items"]

    def test_every_code_has_three_scripts_and_one_positive(self) -> None:
        for code in CODES:
            scripts = [s for s in self.teaching if s["diagnosis"] == code]
            negatives = [s for s in scripts if not s["is_positive"]]
            positives = [s for s in scripts if s["is_positive"]]
            self.assertGreaterEqual(len(negatives), MIN_SCRIPTS, code)
            self.assertGreaterEqual(len(positives), 1, code)

    def test_every_code_has_three_practice_templates(self) -> None:
        for code in CODES:
            templates = [
                item
                for item in self.practice
                if not item["is_positive"] and code in item["diagnosis_codes"]
            ]
            self.assertGreaterEqual(len(templates), MIN_TEMPLATES, code)

    def test_every_script_can_be_retested(self) -> None:
        for script in self.teaching:
            self.assertTrue(script["check"].strip(), script["id"])
            self.assertTrue(script["action"].strip(), script["id"])

    def test_interventions_do_not_claim_guaranteed_learning(self) -> None:
        banned = ("保证学会", "一定学会", "包会")
        for script in self.teaching:
            text = " ".join(
                str(script.get(key) or "")
                for key in ("confirm", "explain", "cue", "action")
            )
            for phrase in banned:
                self.assertNotIn(phrase, text, script["id"])


if __name__ == "__main__":
    unittest.main()
