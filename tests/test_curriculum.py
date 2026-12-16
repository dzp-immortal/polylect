"""Curriculum view and shared learning TSV contract (T33 / PR26).

The curriculum is a view over the existing pack data. These tests check
that the generated view resolves every reference, keeps the 31-lesson
shape, balances the four strands and the eight coverage dimensions, and
exports the same byte-identical TSV to both apps.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import yaml  # type: ignore[import-untyped]

from scripts import curriculum

DATA = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data"
PACK_FILES = {
    "scenarios": "scenarios.yaml",
    "sentences": "sentences.yaml",
    "skills": "skills.yaml",
    "lexicon": "lexicon.yaml",
    "wordlist": "wordlist.yaml",
    "practice-bank": "practice-bank.yaml",
    "teaching-scripts": "teaching-scripts.yaml",
    "contrasts": "contrasts.yaml",
    "audio-manifest": "audio-manifest.yaml",
    "rubrics": "rubrics.yaml",
}


def load_pack() -> dict[str, dict[str, Any]]:
    documents: dict[str, dict[str, Any]] = {}
    for key, name in PACK_FILES.items():
        documents[key] = yaml.safe_load((DATA / name).read_text(encoding="utf-8"))
    return documents


def pack_context() -> curriculum.PackData:
    return curriculum.PackData.from_documents(load_pack())


def scenario_ids() -> list[str]:
    return [str(item["id"]) for item in load_pack()["scenarios"]["scenarios"]]


class CurriculumViewTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    pack: ClassVar[curriculum.PackData]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = curriculum.build(load_pack())
        cls.pack = pack_context()

    def test_curriculum_view_builds_orientation_and_six_scenarios(self) -> None:
        units = {unit["id"]: unit for unit in self.document["units"]}
        lessons = self.document["lessons"]
        self.assertEqual(len(units), 1 + len(scenario_ids()))
        self.assertEqual(len(lessons), 31)
        self.assertEqual(
            {unit["scenario_id"] for unit in units.values() if unit["scenario_id"]},
            set(scenario_ids()),
        )
        scenario_units = [
            unit for unit in self.document["units"] if unit["id"] != "unit-orientation"
        ]
        self.assertTrue(scenario_units)
        for unit in scenario_units:
            unit_lessons = [lesson for lesson in lessons if lesson["unit_id"] == unit["id"]]
            self.assertEqual(len(unit_lessons), 5, unit["id"])
            self.assertEqual(
                sorted(lesson["order"] for lesson in unit_lessons),
                [1, 2, 3, 4, 5],
            )
        orientation = [lesson for lesson in lessons if lesson["unit_id"] == "unit-orientation"]
        self.assertEqual(len(orientation), 1)
        self.assertEqual(orientation[0]["order"], 1)

    def test_curriculum_view_units_align_with_scenarios(self) -> None:
        units = {unit["id"]: unit for unit in self.document["units"]}
        scenarios = {scenario["id"]: scenario for scenario in load_pack()["scenarios"]["scenarios"]}
        for scenario_id, scenario in scenarios.items():
            unit = units[f"unit-{scenario_id}"]
            self.assertEqual(unit["scenario_id"], scenario_id)
            self.assertEqual(unit["title"], scenario["name"])
            self.assertEqual(unit["can_do"], scenario["can_do"])

    def test_curriculum_view_lesson_roles_are_fixed(self) -> None:
        lessons = self.document["lessons"]
        for scenario_id in scenario_ids():
            unit_id = f"unit-{scenario_id}"
            unit_lessons = sorted(
                (lesson for lesson in lessons if lesson["unit_id"] == unit_id),
                key=lambda lesson: lesson["order"],
            )
            self.assertEqual(
                [lesson["order"] for lesson in unit_lessons],
                [1, 2, 3, 4, 5],
            )
            for lesson in unit_lessons:
                self.assertTrue(lesson["title"].strip())
                self.assertTrue(lesson["objective"].strip())
            self.assertIn("听懂", unit_lessons[0]["title"])
            self.assertIn("形式", unit_lessons[1]["title"])
            self.assertIn("产出", unit_lessons[2]["title"])
            self.assertEqual(unit_lessons[3]["title"], "场景任务与修复")
            self.assertIn("迁移", unit_lessons[4]["title"])

    def test_curriculum_view_every_activity_has_contract_fields(self) -> None:
        required = set(curriculum.REQUIRED_ACTIVITY_FIELDS)
        for activity in self.document["activities"]:
            self.assertFalse(required - set(activity), activity["id"])
            for field in required:
                value = activity[field]
                if field == "materials":
                    self.assertIsInstance(value, list)
                    self.assertTrue(value)
                elif field == "order":
                    self.assertIsInstance(value, int)
                elif field in {"feedback_script_id", "practice_item_id", "scenario_id"}:
                    self.assertIsInstance(value, str | None)
                else:
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip(), f"{activity['id']}: {field}")
            self.assertIn(activity["kind"], curriculum.KINDS)
            self.assertIn(activity["strand"], curriculum.STRANDS)
            self.assertIn(activity["assessment_role"], curriculum.ASSESSMENT_ROLES)
            self.assertIn(activity["recording"], curriculum.RECORDING)
            self.assertIn(activity["audio_requirement"], curriculum.AUDIO_REQUIREMENTS)
            self.assertIn(activity["audio_status"], curriculum.AUDIO_STATUSES)

    def test_curriculum_view_material_references_resolve(self) -> None:
        ids = self.pack.material_ids()
        for activity in self.document["activities"]:
            for reference in activity["materials"]:
                kind, separator, identifier = reference.partition(":")
                self.assertTrue(separator, reference)
                self.assertIn(kind, curriculum.MATERIAL_KINDS, reference)
                self.assertIn(identifier, ids[kind], reference)
            if activity["scenario_id"]:
                self.assertIn(activity["scenario_id"], ids["scenario"], activity["id"])
            if activity["feedback_script_id"]:
                self.assertIn(activity["feedback_script_id"], ids["script"], activity["id"])
            if activity["practice_item_id"]:
                self.assertIn(activity["practice_item_id"], ids["practice"], activity["id"])

    def test_curriculum_view_audio_status_is_derived(self) -> None:
        for activity in self.document["activities"]:
            expected = curriculum.derive_audio_status(activity["materials"], self.pack)
            self.assertEqual(activity["audio_status"], expected, activity["id"])
            if activity["audio_status"] != "available":
                self.assertTrue(activity["fallback"].strip(), activity["id"])
                self.assertIn("文本回退", activity["content"], activity["id"])

    def test_curriculum_view_recording_policy(self) -> None:
        activities = self.document["activities"]
        recording = [activity for activity in activities if activity["recording"] != "none"]
        self.assertTrue(recording)
        self.assertTrue(any(activity["recording"] == "optional" for activity in recording))
        self.assertEqual(
            [
                activity["id"]
                for activity in recording
                if activity["kind"] not in {"guided_output", "scenario_task", "transfer"}
            ],
            [],
        )
        self.assertEqual(
            [activity["id"] for activity in activities if activity["recording"] == "required"],
            [],
            "this slice must not require recording in every lesson",
        )

    def test_curriculum_view_practice_ids_are_not_item_ids(self) -> None:
        for activity in self.document["activities"]:
            practice_item_id = activity["practice_item_id"]
            if practice_item_id is None:
                continue
            self.assertRegex(practice_item_id, r"^px-")
            self.assertNotRegex(practice_item_id, r"^w\d{4}$")
            self.assertTrue(
                curriculum.practice_target_id(practice_item_id, self.pack),
                practice_item_id,
            )

    def test_curriculum_view_orientation_offers_the_baseline(self) -> None:
        orientation = [
            activity
            for activity in self.document["activities"]
            if activity["lesson_id"].startswith("les-orientation")
        ]
        placement = [
            activity for activity in orientation if activity["assessment_role"] == "placement"
        ]
        self.assertEqual(len(placement), 1)
        baselines = [
            reference.partition(":")[2]
            for reference in placement[0]["materials"]
            if reference.startswith("baseline:")
        ]
        self.assertEqual(
            set(baselines),
            set(self.pack.baseline_by_id),
            "the orientation entry must expose every placement baseline task",
        )

    def test_curriculum_view_document_is_valid(self) -> None:
        self.assertEqual(curriculum.validate(self.document, load_pack()), [])

    def test_curriculum_view_write_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.yaml"
            second = Path(directory) / "second.yaml"
            curriculum.write(self.document, first)
            curriculum.write(self.document, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_curriculum_view_generated_file_is_current(self) -> None:
        self.assertTrue(curriculum.OUTPUT.is_file())
        self.assertEqual(
            curriculum.OUTPUT.read_text(encoding="utf-8"),
            curriculum.render(self.document),
        )

    def test_curriculum_view_schema_matches_generator(self) -> None:
        schema = yaml.safe_load(curriculum.SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(schema["schema_version"], curriculum.SCHEMA_VERSION)
        self.assertEqual(
            set(schema["activity_fields"]),
            set(curriculum.REQUIRED_ACTIVITY_FIELDS),
        )
        self.assertEqual(set(schema["kind"]), set(curriculum.KINDS))
        self.assertEqual(set(schema["strand"]), set(curriculum.STRANDS))
        self.assertEqual(set(schema["audio_status"]), set(curriculum.AUDIO_STATUSES))
        self.assertEqual(set(schema["material_kinds"]), set(curriculum.MATERIAL_KINDS))

    def test_curriculum_view_content_is_derived_from_the_pack(self) -> None:  # noqa: PLR0912
        scenarios = self.pack.scenario_by_id
        sentences = self.pack.sentence_by_id
        words = self.pack.word_by_id
        for activity in self.document["activities"]:
            if activity["kind"] == "input":
                scenario = scenarios[str(activity["scenario_id"])]
                self.assertIn(str(scenario["name"]), activity["content"])
                for turn in scenario["input_pack"]["transcript"]:
                    self.assertIn(str(turn["hanzi"]), activity["content"])
            elif activity["kind"] == "guided_output":
                sentence_id = next(
                    reference.partition(":")[2]
                    for reference in activity["materials"]
                    if reference.startswith("sentence:")
                )
                sentence = sentences[sentence_id]
                self.assertIn(str(sentence["hanzi"]), activity["content"])
                self.assertIn(str(sentence["roman"]), activity["content"])
            elif activity["kind"] == "scenario_task":
                scenario = scenarios[str(activity["scenario_id"])]
                self.assertIn(str(scenario["can_do"]), activity["content"])
                for strategy in scenario["input_pack"]["repair_strategies"]:
                    self.assertIn(str(strategy), activity["content"])
            elif activity["kind"] == "focus_form":
                skill_reference = next(
                    reference.partition(":")[2]
                    for reference in activity["materials"]
                    if reference.startswith("skill:")
                )
                skill = self.pack.skill_by_id[skill_reference]
                self.assertIn(str(skill["label"]), activity["content"])
            elif activity["kind"] == "discrimination":
                audio_reference = next(
                    reference.partition(":")[2]
                    for reference in activity["materials"]
                    if reference.startswith("audio:")
                )
                asset = self.pack.audio_by_id[audio_reference]
                self.assertNotIn(str(asset["id"]), activity["content"])
                if asset.get("source") == "synthesised":
                    self.assertIn("合成声调哨", activity["content"])
                else:
                    self.assertIn("真人音频", activity["content"])
            elif activity["kind"] == "review" and activity["materials"]:
                for reference in activity["materials"]:
                    kind, _, identifier = reference.partition(":")
                    if kind == "sentence":
                        self.assertIn(str(sentences[identifier]["hanzi"]), activity["content"])
                    if kind == "baseline":
                        baseline = self.pack.baseline_by_id[identifier]
                        self.assertIn(str(baseline["exercise"]), activity["content"])
            if activity["practice_item_id"]:
                target = self.pack.practice_by_id[activity["practice_item_id"]]["target"]
                target_word = words[str(target)]
                expected = str(target_word.get("hanzi_trad") or target_word.get("hanzi") or "")
                if expected:
                    self.assertIn(expected, activity["content"], activity["id"])


class CurriculumCoverageTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    pack: ClassVar[curriculum.PackData]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = curriculum.build(load_pack())
        cls.pack = pack_context()

    def test_curriculum_coverage_has_eight_dimensions_per_unit(self) -> None:
        matrix = {entry["unit_id"]: entry for entry in self.document["coverage_matrix"]}
        self.assertEqual(set(matrix), {unit["id"] for unit in self.document["units"]})
        for entry in self.document["coverage_matrix"]:
            self.assertEqual(
                set(entry["dimensions"]),
                set(curriculum.COVERAGE_DIMENSIONS),
                entry["unit_id"],
            )
            for dimension in curriculum.COVERAGE_DIMENSIONS:
                values = entry["dimensions"][dimension]
                gaps = entry.get("gaps", {})
                self.assertTrue(values or dimension in gaps, f"{entry['unit_id']}: {dimension}")

    def test_curriculum_coverage_ids_resolve(self) -> None:
        ids = self.pack.material_ids()
        allowed = {
            "function": ids["scenario"] | ids["baseline"],
            "phonology": ids["skill"] | ids["contrast"],
            "lexicon": self.pack.lexicon_ids(),
            "construction": ids["sentence"],
            "listening_speaking": ids["question"] | ids["branch"],
            "pragmatics": self.pack.pragmatic_ids(),
            "strategies": self.pack.strategy_ids(),
            "assessment_review": ids["rubric"] | ids["baseline"] | set(curriculum.REVIEW_DAYS),
        }
        for entry in self.document["coverage_matrix"]:
            for dimension, values in entry["dimensions"].items():
                for value in values:
                    self.assertIn(value, allowed[dimension], f"{entry['unit_id']}: {dimension}")

    def test_curriculum_coverage_four_strands_per_unit(self) -> None:
        activities_by_lesson = {
            lesson["id"]: [
                activity for activity in self.document["activities"]
                if activity["lesson_id"] == lesson["id"]
            ]
            for lesson in self.document["lessons"]
        }
        for unit in self.document["units"]:
            lesson_ids = {
                lesson["id"] for lesson in self.document["lessons"]
                if lesson["unit_id"] == unit["id"]
            }
            strands = {
                activity["strand"]
                for lesson_id in lesson_ids
                for activity in activities_by_lesson[lesson_id]
            }
            self.assertEqual(strands, set(curriculum.STRANDS), unit["id"])

    def test_curriculum_coverage_blueprint_covers_each_scenario_unit(self) -> None:
        blueprint = {
            entry["unit_id"]: entry for entry in self.document["assessment_blueprint"]
        }
        for scenario_id in scenario_ids():
            unit_id = f"unit-{scenario_id}"
            self.assertIn(unit_id, blueprint)
            entry = blueprint[unit_id]
            self.assertTrue(entry["formative"])
            self.assertTrue(entry["performance"])
            self.assertEqual(set(entry["delayed_review"]), set(curriculum.REVIEW_DAYS))
            activity_ids = {activity["id"] for activity in self.document["activities"]}
            for key in ("formative", "performance"):
                for activity_id in entry[key]:
                    self.assertIn(activity_id, activity_ids, f"{unit_id}: {key}")

    def test_curriculum_coverage_validation_rejects_a_broken_reference(self) -> None:
        document = curriculum.build(load_pack())
        document["coverage_matrix"][0]["dimensions"]["phonology"] = ["not:a:skill"]
        self.assertTrue(curriculum.validate(document, load_pack()))


class LearningTsvExportTest(unittest.TestCase):
    document: ClassVar[dict[str, Any]]
    pack: ClassVar[curriculum.PackData]
    lessons: ClassVar[str]
    activities: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.document = curriculum.load_curriculum()
        cls.pack = pack_context()
        cls.lessons = curriculum.lessons_text(cls.document)
        cls.activities = curriculum.activities_text(cls.document, cls.pack)

    def test_learning_tsv_export_headers_and_columns(self) -> None:
        lesson_lines = self.lessons.splitlines()
        activity_lines = self.activities.splitlines()
        self.assertEqual(lesson_lines[0], curriculum.LESSONS_HEADER)
        self.assertEqual(activity_lines[0], curriculum.ACTIVITIES_HEADER)
        lesson_columns = len(curriculum.LESSONS_HEADER.split("\t"))
        activity_columns = len(curriculum.ACTIVITIES_HEADER.split("\t"))
        for line in lesson_lines[1:]:
            self.assertEqual(len(line.split("\t")), lesson_columns)
        for line in activity_lines[1:]:
            self.assertEqual(len(line.split("\t")), activity_columns)
        self.assertEqual(len(lesson_lines) - 1, 31)
        self.assertEqual(len(activity_lines) - 1, len(self.document["activities"]))

    def test_learning_tsv_export_carries_objective_and_target(self) -> None:
        rows = [line.split("\t") for line in self.activities.splitlines()[1:]]
        activities = {activity["id"]: activity for activity in self.document["activities"]}
        lesson_columns = curriculum.LESSONS_HEADER.split("\t")
        activity_columns = curriculum.ACTIVITIES_HEADER.split("\t")
        for row in rows:
            record = dict(zip(activity_columns, row, strict=True))
            activity = activities[record["activity_id"]]
            self.assertEqual(record["objective"], activity["objective"])
            expected_target = curriculum.practice_target_id(
                activity["practice_item_id"], self.pack
            )
            self.assertEqual(record["practice_target_id"], expected_target or "")
        lessons = {lesson["id"]: lesson for lesson in self.document["lessons"]}
        for line in self.lessons.splitlines()[1:]:
            record = dict(zip(lesson_columns, line.split("\t"), strict=True))
            self.assertEqual(record["lesson_objective"], lessons[record["lesson_id"]]["objective"])

    def test_learning_tsv_export_content_is_complete_and_escaped(self) -> None:
        columns = curriculum.ACTIVITIES_HEADER.split("\t")
        for line in self.activities.splitlines()[1:]:
            record = dict(zip(columns, line.split("\t"), strict=True))
            self.assertTrue(record["content"].strip())
            self.assertIn("文本回退", record["content"])
            for reference in record["materials"].split(","):
                self.assertRegex(reference, r"^[a-z_]+:")
            if record["audio_status"] != "available":
                self.assertTrue(record["fallback"].strip())
            self.assertNotIn("\n", record["content"])

    def test_learning_tsv_export_matches_both_apps(self) -> None:
        tui = Path(__file__).resolve().parents[1] / "app-tui" / "data"
        android = (
            Path(__file__).resolve().parents[1]
            / "app-android"
            / "app"
            / "src"
            / "main"
            / "assets"
        )
        for name, text in (("lessons.tsv", self.lessons), ("activities.tsv", self.activities)):
            tui_text = (tui / name).read_text(encoding="utf-8")
            android_text = (android / name).read_text(encoding="utf-8")
            self.assertEqual(tui_text, android_text, name)
            self.assertEqual(tui_text, text, name)

    def test_learning_tsv_export_is_deterministic(self) -> None:
        self.assertEqual(self.lessons, curriculum.lessons_text(self.document))
        self.assertEqual(
            self.activities,
            curriculum.activities_text(self.document, self.pack),
        )

    def test_learning_tsv_export_targets_are_shipped_content_items(self) -> None:
        content = Path(__file__).resolve().parents[1] / "app-tui" / "data" / "content.tsv"
        shipped = {
            line.split("\t")[0]
            for line in content.read_text(encoding="utf-8").splitlines()[1:]
            if line
        }
        columns = curriculum.ACTIVITIES_HEADER.split("\t")
        for line in self.activities.splitlines()[1:]:
            record = dict(zip(columns, line.split("\t"), strict=True))
            target = record["practice_target_id"]
            if target:
                self.assertIn(target, shipped, record["activity_id"])


if __name__ == "__main__":
    unittest.main()
