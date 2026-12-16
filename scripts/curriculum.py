"""Generate the learning-mode curriculum view (PR26 / T33).

The curriculum is a *view* over the existing pack files. It references
scenarios, sentences, skills, practice items, teaching scripts, contrasts,
audio assets and placement baselines by id; it never copies them as a
second source of truth. ``content`` is rendered from those references so
the TUI and Android apps can show complete text without parsing YAML.

Run from the repository root:

    python3 scripts/curriculum.py
    python3 scripts/curriculum.py --check
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "packs" / "shanghainese" / "data"
OUTPUT = DATA / "curriculum.yaml"
SCHEMA = DATA / "schema" / "curriculum.yaml"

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

KINDS = (
    "explain",
    "input",
    "comprehension",
    "focus_form",
    "discrimination",
    "guided_output",
    "scenario_task",
    "transfer",
    "review",
)
STRANDS = ("meaning_input", "meaning_output", "language_focus", "fluency")
ASSESSMENT_ROLES = ("practice", "formative", "summative", "placement")
RECORDING = ("none", "optional", "required")
AUDIO_REQUIREMENTS = ("none", "optional", "required")
AUDIO_STATUSES = ("missing", "synthetic_only", "partial", "available")
MATERIAL_KINDS = (
    "scenario",
    "question",
    "branch",
    "sentence",
    "skill",
    "practice",
    "script",
    "contrast",
    "audio",
    "baseline",
)
COVERAGE_DIMENSIONS = (
    "function",
    "phonology",
    "lexicon",
    "construction",
    "listening_speaking",
    "pragmatics",
    "strategies",
    "assessment_review",
)
REVIEW_DAYS = ("day-1", "day-3", "day-7", "day-30")
REQUIRED_ACTIVITY_FIELDS = (
    "id",
    "lesson_id",
    "order",
    "kind",
    "strand",
    "objective",
    "title",
    "instruction",
    "content",
    "materials",
    "success_criterion",
    "feedback_script_id",
    "assessment_role",
    "recording",
    "audio_requirement",
    "audio_status",
    "fallback",
    "practice_item_id",
    "scenario_id",
)

LESSONS_HEADER = (
    "unit_id\tunit_title\tscenario_id\tcan_do\tlesson_id\tlesson_order"
    "\tlesson_title\tlesson_objective\taudio_summary"
)
ACTIVITIES_HEADER = (
    "activity_id\tlesson_id\tactivity_order\tkind\tstrand\tobjective\ttitle"
    "\tinstruction\tcontent\tmaterials\tsuccess_criterion\tfeedback_script_id"
    "\tassessment_role\trecording\taudio_requirement\taudio_status\tfallback"
    "\tpractice_item_id\tpractice_target_id\tscenario_id"
)

PRINCIPLES = (
    "backward_design",
    "four_strands",
    "meaning_first_input",
    "focus_on_form",
    "perception_to_production",
    "retrieval_spacing",
    "feedback_contract",
    "intelligibility_over_accent",
    "audio_optional_with_fallback",
)
SCOPE = {
    "target_variety": "上海市区中派",
    "version": "0.0.1",
    "non_goals": [
        "不做真实音频播放器",
        "不做持久化学习者数据库或账号",
        "不做句级自动评分或自由对话",
    ],
}
ORIENTATION_UNIT_ID = "unit-orientation"
ORIENTATION_LESSON_ID = "les-orientation-01"

FOCUS_KINDS = frozenset(
    {"tone", "perception", "tone-class", "entering", "voicing", "final", "rhythm"}
)
CONTRAST_FOR_SKILL = {
    "final:aq/eq": "aq_eq",
    "final:eq/aq": "aq_eq",
    "final:an/aon": "an_aon",
    "final:aon/an": "an_aon",
    "final:oe/uoe": "oe_uoe",
    "final:uoe/oe": "oe_uoe",
    "final:iu/ioe": "iu_ioe",
    "final:ioe/iu": "iu_ioe",
}
CARRIER_ORDER = {"frame": 0, "word": 1, "syllable": 2}
LEXICON_ENTRIES_PER_UNIT = 3
EXPECTED_LESSONS = 31


class CurriculumError(ValueError):
    """Raised when the curriculum cannot be built from the pack."""


def _is_synthetic_audio(asset: dict[str, Any]) -> bool:
    """Prefer human audio over tone sweeps when both exist (D78)."""
    return str(asset.get("source")) == "synthesised" or str(
        asset.get("speaker_id")
    ) == "synthetic"


def _items(document: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = document.get(key)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _index(items: Sequence[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    return {str(item[key]): item for item in items if key in item}


def _text(value: Any) -> str:
    return str(value).replace("\t", " ").replace("\n", " ").strip()


def _dimension_name(dimension: dict[str, Any]) -> str:
    return str(dimension.get("name") or dimension.get("dimension") or "")


def _learner_dimension_name(name: str) -> str:
    return {
        "task_completion": "完成任务",
        "production_intelligibility": "说得能听懂",
        "fluency": "流利",
        "politeness": "礼貌",
    }.get(name, name)


@dataclass(frozen=True)
class PackData:
    """Indexed views of the pack files the curriculum references."""

    scenarios: tuple[dict[str, Any], ...]
    sentences: tuple[dict[str, Any], ...]
    skills: tuple[dict[str, Any], ...]
    baseline: tuple[dict[str, Any], ...]
    lexicon: tuple[dict[str, Any], ...]
    words: tuple[dict[str, Any], ...]
    practice: tuple[dict[str, Any], ...]
    scripts: tuple[dict[str, Any], ...]
    contrasts: tuple[dict[str, Any], ...]
    audio: tuple[dict[str, Any], ...]
    rubrics: tuple[dict[str, Any], ...]
    scenario_by_id: dict[str, dict[str, Any]]
    sentence_by_id: dict[str, dict[str, Any]]
    skill_by_id: dict[str, dict[str, Any]]
    baseline_by_id: dict[str, dict[str, Any]]
    lexicon_by_id: dict[str, dict[str, Any]]
    word_by_id: dict[str, dict[str, Any]]
    practice_by_id: dict[str, dict[str, Any]]
    script_by_id: dict[str, dict[str, Any]]
    contrast_by_id: dict[str, dict[str, Any]]
    audio_by_id: dict[str, dict[str, Any]]
    rubric_by_id: dict[str, dict[str, Any]]
    question_by_id: dict[str, dict[str, Any]]
    branch_by_id: dict[str, dict[str, Any]]

    @classmethod
    def from_documents(cls, documents: dict[str, dict[str, Any]]) -> PackData:
        scenarios = tuple(_items(documents.get("scenarios", {}), "scenarios"))
        sentences = tuple(_items(documents.get("sentences", {}), "sentences"))
        skills_doc = documents.get("skills", {})
        skills = tuple(_items(skills_doc, "skills"))
        baseline = tuple(_items(skills_doc, "baseline"))
        lexicon = tuple(_items(documents.get("lexicon", {}), "entries"))
        words = tuple(_items(documents.get("wordlist", {}), "entries"))
        practice = tuple(_items(documents.get("practice-bank", {}), "items"))
        scripts = tuple(_items(documents.get("teaching-scripts", {}), "scripts"))
        contrasts = tuple(_items(documents.get("contrasts", {}), "contrasts"))
        audio = tuple(_items(documents.get("audio-manifest", {}), "assets"))
        rubrics = tuple(_items(documents.get("rubrics", {}), "rubrics"))

        questions: dict[str, dict[str, Any]] = {}
        branches: dict[str, dict[str, Any]] = {}
        for scenario in scenarios:
            for question in scenario.get("comprehension_answers") or []:
                if isinstance(question, dict) and question.get("id"):
                    questions[str(question["id"])] = question
            for branch in scenario.get("branches") or []:
                if isinstance(branch, dict) and branch.get("id"):
                    branches[str(branch["id"])] = branch

        return cls(
            scenarios=scenarios,
            sentences=sentences,
            skills=skills,
            baseline=baseline,
            lexicon=lexicon,
            words=words,
            practice=practice,
            scripts=scripts,
            contrasts=contrasts,
            audio=audio,
            rubrics=rubrics,
            scenario_by_id=_index(scenarios, "id"),
            sentence_by_id=_index(sentences, "id"),
            skill_by_id=_index(skills, "id"),
            baseline_by_id=_index(baseline, "id"),
            lexicon_by_id=_index(lexicon, "word_id"),
            word_by_id=_index(words, "id"),
            practice_by_id=_index(practice, "id"),
            script_by_id=_index(scripts, "id"),
            contrast_by_id=_index(contrasts, "id"),
            audio_by_id=_index(audio, "id"),
            rubric_by_id=_index(rubrics, "id"),
            question_by_id=questions,
            branch_by_id=branches,
        )

    def material_ids(self) -> dict[str, set[str]]:
        return {
            "scenario": set(self.scenario_by_id),
            "question": set(self.question_by_id),
            "branch": set(self.branch_by_id),
            "sentence": set(self.sentence_by_id),
            "skill": set(self.skill_by_id),
            "practice": set(self.practice_by_id),
            "script": set(self.script_by_id),
            "contrast": set(self.contrast_by_id),
            "audio": set(self.audio_by_id),
            "baseline": set(self.baseline_by_id),
            "rubric": set(self.rubric_by_id),
        }

    def lexicon_ids(self) -> set[str]:
        return set(self.lexicon_by_id)

    def pragmatic_ids(self) -> set[str]:
        values: set[str] = set()
        for rubric in self.rubrics:
            for dimension in rubric.get("dimensions") or []:
                if isinstance(dimension, dict) and _dimension_name(dimension):
                    values.add(_dimension_name(dimension))
        return values

    def strategy_ids(self) -> set[str]:
        values: set[str] = set()
        for scenario in self.scenarios:
            for strategy in scenario.get("input_pack", {}).get("repair_strategies") or []:
                values.add(str(strategy))
        return values

    def words_for_scenario(self, scenario: dict[str, Any]) -> set[str]:
        words: set[str] = set()
        for sentence_id in scenario.get("sentences") or []:
            sentence = self.sentence_by_id.get(str(sentence_id))
            if sentence:
                words.update(str(item) for item in sentence.get("items") or [])
        return words

    def content_words(self) -> set[str]:
        """Word ids the TUI/Android practice TSV ships (scenario words)."""
        shipped: set[str] = set()
        for entry in self.lexicon:
            scenario = (entry.get("scenarios") or [""])[0]
            if not scenario:
                continue
            for word_id in entry.get("items") or []:
                shipped.add(str(word_id))
        return shipped

    def skills_for_scenario(self, scenario: dict[str, Any]) -> list[str]:
        counts: Counter[str] = Counter()
        for word_id in sorted(self.words_for_scenario(scenario)):
            word = self.word_by_id.get(word_id)
            if word is None:
                continue
            for skill_id in word.get("skills") or []:
                skill = self.skill_by_id.get(str(skill_id))
                if skill and str(skill.get("kind")) in FOCUS_KINDS:
                    counts[str(skill_id)] += 1
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [skill_id for skill_id, _ in ranked]

    def lexicon_for_scenario(self, scenario: dict[str, Any]) -> list[str]:
        words = self.words_for_scenario(scenario)
        matching = [
            entry
            for entry in self.lexicon
            if set(str(item) for item in entry.get("items") or []) & words
        ]
        matching.sort(
            key=lambda entry: (
                -len(set(str(item) for item in entry.get("items") or []) & words),
                str(entry["word_id"]),
            )
        )
        fallback = [
            entry
            for entry in self.lexicon
            if str(scenario["id"]) in (entry.get("scenarios") or [])
        ]
        fallback.sort(key=lambda entry: str(entry["word_id"]))
        selected: list[str] = []
        for entry in [*matching, *fallback]:
            identifier = str(entry["word_id"])
            if identifier not in selected:
                selected.append(identifier)
            if len(selected) == LEXICON_ENTRIES_PER_UNIT:
                break
        return selected

    def contrast_for_scenario(self, scenario: dict[str, Any], skills: Sequence[str]) -> str | None:
        kind: str | None = None
        for skill_id in skills:
            mapped = CONTRAST_FOR_SKILL.get(skill_id)
            if mapped:
                kind = mapped
                break
            if skill_id.startswith(("tone:YinRu", "tone:YangRu")):
                kind = "entering"
                break
            if skill_id.startswith("voicing:"):
                kind = "voicing"
                break
        if kind is None and skills:
            prefix = skills[0].split(":", 1)[0]
            if prefix == "entering":
                kind = "entering"
            elif prefix == "voicing":
                kind = "voicing"
        candidates = sorted(
            (contrast for contrast in self.contrasts if str(contrast.get("kind")) == kind),
            key=lambda contrast: str(contrast["id"]),
        )
        if candidates:
            return str(candidates[0]["id"])
        ordered = sorted(self.contrasts, key=lambda contrast: str(contrast["id"]))
        if not ordered:
            return None
        index = sorted(self.scenario_by_id).index(str(scenario["id"])) % len(ordered)
        return str(ordered[index]["id"])

    def practice_for_scenario(
        self, scenario: dict[str, Any], skills: Sequence[str]
    ) -> str:
        words = self.words_for_scenario(scenario)
        shipped = self.content_words()
        candidates = [
            item
            for item in self.practice
            if str(item.get("target")) in words and str(item.get("target")) in shipped
        ]
        if not candidates:
            for skill_id in skills:
                matches = [
                    item
                    for item in self.practice
                    if skill_id in (item.get("skill_ids") or [])
                ]
                candidates = [
                    item for item in matches if str(item.get("target")) in shipped
                ] or matches
                if candidates:
                    break
        if not candidates:
            candidates = [
                item for item in self.practice if str(item.get("target")) in shipped
            ] or list(self.practice)
        ordered = sorted(
            candidates,
            key=lambda item: (
                CARRIER_ORDER.get(str(item.get("carrier")), 9),
                str(item["id"]),
            ),
        )
        if not ordered:
            raise CurriculumError(f"no practice item for {scenario['id']}")
        return str(ordered[0]["id"])

    def audio_for_scenario(self, scenario: dict[str, Any]) -> str | None:
        words = self.words_for_scenario(scenario)
        counts = Counter(
            str(self.word_by_id[word_id].get("tone5"))
            for word_id in words
            if word_id in self.word_by_id
        )
        assets = sorted(self.audio, key=lambda asset: str(asset["id"]))
        if not assets:
            return None
        ranked = sorted(
            assets,
            key=lambda asset: (
                _is_synthetic_audio(asset),
                -counts[str(asset.get("tone5"))],
                str(asset["id"]),
            ),
        )
        return str(ranked[0]["id"])

    def rubric_for_scenario(self, scenario: dict[str, Any]) -> dict[str, Any] | None:
        matches = sorted(
            (
                rubric
                for rubric in self.rubrics
                if str(rubric.get("scenario")) == str(scenario["id"])
            ),
            key=lambda rubric: str(rubric["id"]),
        )
        return matches[0] if matches else None

    def practice_target(self, practice_item_id: str | None) -> str:
        if not practice_item_id:
            return ""
        item = self.practice_by_id.get(practice_item_id)
        return str(item.get("target")) if item else ""


def load_documents(data: Path = DATA) -> dict[str, dict[str, Any]]:
    documents: dict[str, dict[str, Any]] = {}
    for key, name in PACK_FILES.items():
        path = data / name
        if not path.is_file():
            raise CurriculumError(f"missing data file: {path}")
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise CurriculumError(f"not a mapping: {path}")
        documents[key] = document
    return documents


def derive_audio_status(materials: Sequence[str], pack: PackData) -> str:
    """Derive the honest audio status from the manifest, never from hope."""
    references = [
        reference.partition(":")[2]
        for reference in materials
        if reference.startswith("audio:")
    ]
    if not references:
        return "missing"
    assets = [
        pack.audio_by_id[identifier]
        for identifier in references
        if identifier in pack.audio_by_id
    ]
    if not assets or len(assets) != len(references):
        return "missing"
    sources = {str(asset.get("source")) for asset in assets}
    if sources == {"synthesised"}:
        return "synthetic_only"
    if "synthesised" in sources:
        return "partial"
    return "available"


def _render_reference(reference: str, kind: str, pack: PackData) -> str:  # noqa: PLR0911, PLR0912
    namespace, _, identifier = reference.partition(":")
    if namespace == "scenario":
        scenario = pack.scenario_by_id[identifier]
        target = _text(scenario["can_do"])
        fragment = f"场景：{_text(scenario['name'])}；目标：{target}"
        if kind == "input":
            transcript = "；".join(
                f"{_text(turn.get('speaker', ''))}：{_text(turn.get('hanzi', ''))}"
                f"（{_text(turn.get('roman', ''))}）"
                for turn in scenario.get("input_pack", {}).get("transcript") or []
                if isinstance(turn, dict)
            )
            if transcript:
                fragment += f"；对话：{transcript}"
        return fragment
    if namespace == "question":
        question = pack.question_by_id[identifier]
        suffix = "" if kind == "input" else f"（参考答案：{_text(question.get('answer', ''))}）"
        return f"问题：{_text(question.get('question', ''))}{suffix}"
    if namespace == "branch":
        branch = pack.branch_by_id[identifier]
        label = {
            "opening": "开场",
            "new_response": "新回应",
        }.get(str(branch.get("kind", "")), "回应")
        return (
            f"{label}：{_text(branch.get('hanzi', ''))} / {_text(branch.get('roman', ''))}"
            f" / {_text(branch.get('gloss', ''))}"
        )
    if namespace == "sentence":
        sentence = pack.sentence_by_id[identifier]
        return (
            f"例句：{_text(sentence.get('hanzi', ''))}"
            f"（{_text(sentence.get('roman', ''))}，{_text(sentence.get('gloss', ''))}）"
        )
    if namespace == "skill":
        skill = pack.skill_by_id[identifier]
        return f"学习重点：{_text(skill.get('label', ''))}"
    if namespace == "practice":
        item = pack.practice_by_id[identifier]
        word = pack.word_by_id.get(str(item.get("target")))
        target_text = ""
        if word:
            hanzi = _text(word.get("hanzi_trad") or word.get("hanzi") or "")
            roman = _text(word.get("roman", {}).get("text", ""))
            gloss = _text(word.get("gloss", ""))
            inside = f"{roman}，{gloss}" if gloss else roman
            target_text = f"{hanzi}（{inside}）"
        return f"跟读目标：{target_text}".strip()
    if namespace == "script":
        script = pack.script_by_id[identifier]
        return (
            f"反馈提示：确认「{_text(script.get('confirm', ''))}」；"
            f"提示「{_text(script.get('cue', ''))}」；行动「{_text(script.get('action', ''))}」"
        )
    if namespace == "contrast":
        contrast = pack.contrast_by_id[identifier]
        raw_feature = str(contrast.get("differing_feature", ""))
        feature = {"final": "韵母", "tone": "声调", "voicing": "清浊"}.get(
            raw_feature, _text(raw_feature)
        )
        return (
            f"最小对立：{_text(contrast.get('a', ''))} / {_text(contrast.get('b', ''))}"
            f"（差异：{feature}）"
        )
    if namespace == "audio":
        asset = pack.audio_by_id[identifier]
        source = _text(asset.get("source", ""))
        if source == "synthesised":
            return "音频：合成声调哨（只演示声调走向，不是真人示范）"
        return "音频：真人音频（可播放时用于听辨）"
    if namespace == "baseline":
        baseline = pack.baseline_by_id[identifier]
        return (
            f"基线任务：{_text(baseline.get('exercise', ''))}"
            f"（{_text(baseline.get('family', ''))}；"
            f"线索 {_text(baseline.get('cue', ''))}，目标 {_text(baseline.get('target', ''))}）"
        )
    return ""


def render_content(  # noqa: PLR0913, PLR0917
    kind: str,
    materials: Sequence[str],
    scenario_id: str | None,
    pack: PackData,
    fallback: str,
    audio_status: str,
) -> str:
    fragments = [_render_reference(reference, kind, pack) for reference in materials]
    scenario = pack.scenario_by_id.get(scenario_id or "")
    if scenario is not None and kind in {"scenario_task", "transfer"}:
        phase_label = {
            "rehearsal": "排练",
            "formal": "正式任务",
            "repair": "修复",
        }
        cycles = "；".join(
            f"{phase_label.get(str(cycle.get('phase', '')), _text(cycle.get('phase', '')))}："
            f"{_text(cycle.get('note', ''))}"
            for cycle in scenario.get("cycles") or []
            if isinstance(cycle, dict)
        )
        strategy_label = {
            "request_repeat": "请对方重复",
            "confirm_price": "确认价格",
            "confirm_identity": "确认身份",
            "ask_clarify": "请对方澄清",
        }
        strategies_zh = "、".join(
            f"{strategy_label.get(str(strategy), str(strategy))}（{str(strategy)}）"
            for strategy in scenario.get("input_pack", {}).get("repair_strategies") or []
        )
        fragments.append(f"练习步骤：{cycles}")
        fragments.append(f"卡住时怎么说：{strategies_zh}")
        rubric = pack.rubric_for_scenario(scenario)
        if rubric:
            dimensions = "、".join(
                f"{_learner_dimension_name(_dimension_name(dimension))}"
                f"({dimension.get('weight', '')})"
                for dimension in rubric.get("dimensions") or []
                if isinstance(dimension, dict)
            )
            fragments.append(f"自评维度：{dimensions}")
    if kind == "transfer":
        fragments.append("迁移：换新回应/新载体，首次尝试记 Test，不即时反馈或重试")
    if kind == "review":
        fragments.append(
            "复习提示：第 1 / 3 / 7 / 30 天回来看看（只作提示，当前版本不保存长期复习队列）"
        )
    if audio_status != "available" and fallback.strip():
        fragments.append(f"文本回退：{_text(fallback)}")
    return "；".join(fragment for fragment in fragments if fragment)


def _orientation_unit() -> dict[str, Any]:
    return {
        "id": ORIENTATION_UNIT_ID,
        "title": "第 0 单元：先会用这门课",
        "scenario_id": None,
        "can_do": "知道怎么用学习模式，能辨认声调高低与罗马字，完成基线/跳级说明",
    }


def _orientation_lesson() -> dict[str, Any]:
    return {
        "id": ORIENTATION_LESSON_ID,
        "unit_id": ORIENTATION_UNIT_ID,
        "order": 1,
        "title": "声音地图与学习方式",
        "objective": "知道先理解、再辨听、再产出的学习顺序",
    }


def _scenario_unit(scenario: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"unit-{scenario['id']}",
        "title": str(scenario["name"]),
        "scenario_id": str(scenario["id"]),
        "can_do": str(scenario["can_do"]),
    }


def _scenario_lessons(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    name = str(scenario["name"])
    unit_id = f"unit-{scenario['id']}"
    roles = (
        (f"听懂{name}", f"听懂{name}场景对话的大意并回答关键信息"),
        ("形式聚焦与辨听", f"聚焦{name}场景的关键形式并做听辨/自检"),
        ("带提示产出", f"用{name}场景的语块做半提示产出"),
        ("场景任务与修复", f"完成{scenario['can_do']}并在新回应后修复"),
        ("迁移与间隔复习", "换新回应/新载体完成迁移检查，并记下 Day 1/3/7/30 复习提示"),
    )
    return [
        {
            "id": f"les-{scenario['id']}-{order:02d}",
            "unit_id": unit_id,
            "order": order,
            "title": title,
            "objective": objective,
        }
        for order, (title, objective) in enumerate(roles, start=1)
    ]


def _make_activity(
    activity_id: str,
    spec: dict[str, Any],
    pack: PackData,
) -> dict[str, Any]:
    materials = [str(reference) for reference in spec["materials"]]
    audio_status = derive_audio_status(materials, pack)
    activity = dict(spec)
    activity["id"] = activity_id
    activity["materials"] = materials
    activity["audio_status"] = audio_status
    activity["content"] = render_content(
        str(spec["kind"]),
        materials,
        str(spec["scenario_id"]) if spec.get("scenario_id") else None,
        pack,
        str(spec["fallback"]),
        audio_status,
    )
    return activity


def _common_spec(  # noqa: PLR0913, PLR0917
    lesson_id: str,
    order: int,
    kind: str,
    strand: str,
    objective: str,
    title: str,
    instruction: str,
    materials: Sequence[str],
    success_criterion: str,
    assessment_role: str,
    recording: str,
    audio_requirement: str,
    fallback: str,
    scenario_id: str | None,
    feedback_script_id: str | None = None,
    practice_item_id: str | None = None,
) -> dict[str, Any]:
    return {
        "lesson_id": lesson_id,
        "order": order,
        "kind": kind,
        "strand": strand,
        "objective": objective,
        "title": title,
        "instruction": instruction,
        "materials": list(materials),
        "success_criterion": success_criterion,
        "feedback_script_id": feedback_script_id,
        "assessment_role": assessment_role,
        "recording": recording,
        "audio_requirement": audio_requirement,
        "fallback": fallback,
        "practice_item_id": practice_item_id,
        "scenario_id": scenario_id,
    }


def _orientation_activities(pack: PackData) -> list[dict[str, Any]]:
    audio = sorted(pack.audio, key=lambda asset: str(asset["id"]))
    tone_skills = [
        identifier
        for identifier in sorted(pack.skill_by_id)
        if identifier.startswith("perception:tone:")
        or (identifier.startswith("tone:") and identifier.endswith(":single"))
    ]
    skills = tone_skills or sorted(pack.skill_by_id)
    first_skill = skills[0] if skills else ""
    second_skill = skills[1] if len(skills) > 1 else first_skill
    tone_name = first_skill.rsplit(":", 1)[-1]
    matching_audio = sorted(
        (asset for asset in audio if str(asset.get("tone5")) == tone_name),
        key=lambda asset: (_is_synthetic_audio(asset), str(asset["id"])),
    )
    audio_id = str((matching_audio or audio)[0]["id"]) if audio else None
    contrasts = sorted(pack.contrast_by_id)
    contrast_id = contrasts[0] if contrasts else None
    sentences = sorted(pack.sentence_by_id)
    sentence_id = sentences[0] if sentences else None
    baselines = [str(item["id"]) for item in pack.baseline]
    fallback_audio = "只有合成声调哨，没有真人示范音：按文本与罗马字理解声调走向，不冒充听力训练。"
    fallback_placement = (
        "没有真人音频：基线中的听力项按文本/罗马字回退，只记录 Test/TestOut/Unseen，"
        "不声称已掌握听力。"
    )
    fallback_speaking = "没有真人示范音：按罗马字和释义跟读自检；不录音、不计掌握度。"

    materials = [f"skill:{first_skill}"]
    if audio_id:
        materials.append(f"audio:{audio_id}")
    if contrast_id:
        materials.append(f"contrast:{contrast_id}")
    return [
        _make_activity(
            "act-orientation-01-01",
            _common_spec(
                ORIENTATION_LESSON_ID,
                1,
                "explain",
                "meaning_input",
                "知道先理解、再辨听、再产出的学习顺序，并能辨认声调高低与罗马字",
                "声音地图与学习方式",
                "先看声音地图和罗马字示例，再决定从哪一课开始；没有真人音频时只使用合成声调哨与文本说明。",
                materials,
                "能说出先理解、再辨听、再产出的顺序，并能指出一个声调与罗马字的对应",
                "formative",
                "none",
                "optional",
                fallback_audio,
                None,
            ),
            pack,
        ),
        _make_activity(
            "act-orientation-01-02",
            _common_spec(
                ORIENTATION_LESSON_ID,
                2,
                "review",
                "language_focus",
                "辨认声调高低、罗马字与本课的最小对立示例",
                "辨认声调与罗马字",
                "用声调示例和最小对立做一次自检，只选一个主焦点；没有真人音频时只做文本/合成哨自检。",
                [
                    f"skill:{second_skill}",
                    *([f"contrast:{contrast_id}"] if contrast_id else []),
                ],
                "能指出一个声调和罗马字的对应，并说出一个最小对立差异",
                "practice",
                "none",
                "optional",
                fallback_audio,
                None,
            ),
            pack,
        ),
        _make_activity(
            "act-orientation-01-03",
            _common_spec(
                ORIENTATION_LESSON_ID,
                3,
                "review",
                "meaning_output",
                "用基线任务做 Placement + Test：已通过项标 TestOut，"
                "未通过项进入练习，未测项保持 Unseen",
                "基线/跳级：先测已经会什么",
                "只按基线任务记录首次 Test 尝试，不写背景推断或群体预测；重测另记练习。",
                [f"baseline:{identifier}" for identifier in baselines],
                "完成可做的基线项；未测项保持 Unseen，听力项在无音频时保持 pending",
                "placement",
                "none",
                "required",
                fallback_placement,
                None,
            ),
            pack,
        ),
        _make_activity(
            "act-orientation-01-04",
            _common_spec(
                ORIENTATION_LESSON_ID,
                4,
                "review",
                "fluency",
                "先用一句场景话开口，不求一次读对，先建立敢说的节奏",
                "先开口说一句",
                "看罗马字和释义说一句场景话；不录音、不计掌握度，只为进入学习状态。",
                [f"sentence:{sentence_id}"] if sentence_id else [f"skill:{first_skill}"],
                "能看着罗马字说出一句场景话，或指出卡住的地方",
                "practice",
                "none",
                "optional",
                fallback_speaking,
                None,
            ),
            pack,
        ),
    ]


def _scenario_activities(scenario: dict[str, Any], pack: PackData) -> list[dict[str, Any]]:
    scenario_id = str(scenario["id"])
    name = str(scenario["name"])
    lesson_ids = [f"les-{scenario_id}-{order:02d}" for order in range(1, 6)]
    sentence_ids = [str(identifier) for identifier in scenario.get("sentences") or []]
    question_ids = [
        str(question["id"])
        for question in scenario.get("comprehension_answers") or []
        if isinstance(question, dict) and question.get("id")
    ]
    branch_ids = [
        str(branch["id"])
        for branch in scenario.get("branches") or []
        if isinstance(branch, dict) and branch.get("id")
    ]
    skills = pack.skills_for_scenario(scenario)
    skill_id = skills[0] if skills else ""
    contrast_id = pack.contrast_for_scenario(scenario, skills[:2])
    practice_id = pack.practice_for_scenario(scenario, skills[:2])
    practice = pack.practice_by_id[practice_id]
    script_id = str(practice.get("feedback_script_id") or "") or None
    audio_id = pack.audio_for_scenario(scenario)
    guided_sentence = sentence_ids[0] if sentence_ids else None
    transfer_sentence = sentence_ids[-1] if sentence_ids else guided_sentence
    new_response = next(
        (
            str(branch["id"])
            for branch in scenario.get("branches") or []
            if isinstance(branch, dict) and branch.get("kind") == "new_response"
        ),
        branch_ids[-1] if branch_ids else None,
    )
    fallback_audio = (
        "没有真人音频：按文本/罗马字/释义完成理解题，"
        "并明确这是文本回退，不冒充听力训练。"
    )
    fallback_form = (
        "没有真人示范音：按罗马字/释义做文本形式自检；"
        "合成声调哨只演示走向，不冒充真人音节示范。"
    )
    fallback_output = (
        "没有真人示范音：按罗马字和释义跟读；录音只作练习态诊断，不计测试分数，"
        "不把文本回退冒充听力训练。"
    )
    fallback_task = "无真人音频：由真人/自评按 rubric 执行角色任务；不冒充自动对话或听力训练。"

    materials_input = [
        f"scenario:{scenario_id}",
        *[f"question:{identifier}" for identifier in question_ids],
    ]
    materials_form = [
        f"skill:{skill_id}",
        *([f"contrast:{contrast_id}"] if contrast_id else []),
        *([f"sentence:{guided_sentence}"] if guided_sentence else []),
    ]
    materials_discrimination = [
        f"skill:{skill_id}",
        *([f"contrast:{contrast_id}"] if contrast_id else []),
        *([f"audio:{audio_id}"] if audio_id else []),
    ]
    materials_output = [
        *([f"sentence:{guided_sentence}"] if guided_sentence else []),
        f"practice:{practice_id}",
        f"skill:{skill_id}",
        *([f"script:{script_id}"] if script_id else []),
    ]
    materials_task = [
        f"scenario:{scenario_id}",
        *[f"branch:{identifier}" for identifier in branch_ids],
        f"practice:{practice_id}",
        f"skill:{skill_id}",
        *([f"script:{script_id}"] if script_id else []),
    ]
    materials_transfer = [
        f"scenario:{scenario_id}",
        *([f"branch:{new_response}"] if new_response else []),
        *([f"sentence:{transfer_sentence}"] if transfer_sentence else []),
        f"practice:{practice_id}",
        f"skill:{skill_id}",
    ]
    materials_review = [
        *[f"sentence:{identifier}" for identifier in sentence_ids],
        f"skill:{skill_id}",
    ]

    first_lesson, second_lesson, third_lesson, fourth_lesson, fifth_lesson = lesson_ids
    success = str(practice.get("success_criterion") or "完成本活动的主要目标")
    activities = [
        _make_activity(
            f"act-{scenario_id}-01-01",
            _common_spec(
                first_lesson,
                1,
                "input",
                "meaning_input",
                f"听懂{name}场景的关键信息",
                f"先听懂{name}",
                "先看场景目标，再理解对话；音频缺失时使用文本/罗马字回退。",
                materials_input,
                "能说出场景目标，并指出一个关键信息或没听清的地方",
                "formative",
                "none",
                "required",
                fallback_audio,
                scenario_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-01-02",
            _common_spec(
                first_lesson,
                2,
                "comprehension",
                "meaning_input",
                f"回答{name}场景的理解题并核对关键信息",
                "回答理解题",
                "先无字幕作答，再揭示核对；文本回退只完成理解目标。",
                materials_input,
                "能回答两个关键信息问题，或指出没听清/没理解的地方",
                "formative",
                "none",
                "required",
                fallback_audio,
                scenario_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-02-01",
            _common_spec(
                second_lesson,
                1,
                "focus_form",
                "language_focus",
                f"聚焦{name}场景的关键形式并做文本自检",
                "抓住关键形式",
                "先看形式与最小对立，再回到场景句子；只选一个主焦点。",
                materials_form,
                "能指出一个关键形式，并在罗马字/释义中找到它",
                "practice",
                "none",
                "optional",
                fallback_form,
                scenario_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-02-02",
            _common_spec(
                second_lesson,
                2,
                "discrimination",
                "language_focus",
                f"用合成声调哨与最小对立做{name}场景的听辨/自检",
                "辨听与自检",
                "听合成声调哨或看文本，判断声调走向/最小对立差异；没有真人音频时只做文本回退。",
                materials_discrimination,
                "能说出一次声调走向或最小对立差异，并知道这是合成/文本自检",
                "practice",
                "none",
                "optional",
                fallback_form,
                scenario_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-03-01",
            _common_spec(
                third_lesson,
                1,
                "guided_output",
                "meaning_output",
                f"用{name}场景的语块做半提示产出",
                "带提示说出来",
                "看罗马字和释义说一句场景话；允许提示，先完成再求准确。",
                materials_output,
                success,
                "practice",
                "optional",
                "optional",
                fallback_output,
                scenario_id,
                feedback_script_id=script_id,
                practice_item_id=practice_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-04-01",
            _common_spec(
                fourth_lesson,
                1,
                "scenario_task",
                "meaning_output",
                f"完成{scenario['can_do']}并在新回应后修复",
                "场景任务与修复",
                "按排练→正式→修复完成角色任务；测试态先记录首次 Test，"
                "不即时提示或重试；重试另记练习。",
                materials_task,
                "完成任务清单、可懂度/费力分开记录、至少一次修复使任务继续",
                "summative",
                "optional",
                "required",
                fallback_task,
                scenario_id,
                feedback_script_id=script_id,
                practice_item_id=practice_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-05-01",
            _common_spec(
                fifth_lesson,
                1,
                "transfer",
                "fluency",
                "换新回应/新载体完成迁移检查",
                "迁移测试：换新回应",
                "换一条新回应完成出口检查；首次尝试记 Test，不即时反馈或重试。",
                materials_transfer,
                "能在新回应下完成任务，并指出一个需要复习的节点",
                "summative",
                "optional",
                "optional",
                fallback_task,
                scenario_id,
                practice_item_id=practice_id,
            ),
            pack,
        ),
        _make_activity(
            f"act-{scenario_id}-05-02",
            _common_spec(
                fifth_lesson,
                2,
                "review",
                "fluency",
                "回看本单元句子与形式，安排 Day 1/3/7/30 复习提示",
                "间隔复习提示",
                "按提示回看句子和形式；本切片只显示复习提示，不假装已持久化复习队列。",
                materials_review,
                "能选出一句要复习的话，并说出下一次复习的提示节点",
                "practice",
                "none",
                "none",
                fallback_task,
                scenario_id,
            ),
            pack,
        ),
    ]
    return [activity for activity in activities if activity["lesson_id"] in lesson_ids]


def _orientation_coverage(pack: PackData) -> dict[str, Any]:
    baseline_ids = sorted(pack.baseline_by_id)
    scenarios = sorted(pack.scenarios, key=lambda scenario: str(scenario["id"]))
    first_scenario = scenarios[0] if scenarios else None
    questions = sorted(pack.question_by_id)
    branches = sorted(pack.branch_by_id)
    sentences = sorted(pack.sentence_by_id)
    lexicons = sorted(pack.lexicon_by_id)
    if first_scenario is not None:
        baseline_target = next(
            (
                str(baseline["target"])
                for baseline in pack.baseline
                if str(baseline.get("target", "")).startswith("w")
            ),
            "",
        )
        containing = [
            identifier
            for identifier, entry in pack.lexicon_by_id.items()
            if baseline_target in [str(item) for item in entry.get("items") or []]
        ]
        lexicons = sorted(containing) or lexicons
    dimensions = {
        "function": baseline_ids[:2],
        "phonology": [str(skill_id) for skill_id in sorted(pack.skill_by_id)[:2]],
        "lexicon": lexicons[:1],
        "construction": sentences[:1],
        "listening_speaking": [*questions[:1], *branches[:1]],
        "pragmatics": sorted(pack.pragmatic_ids())[:2],
        "strategies": sorted(pack.strategy_ids())[:2],
        "assessment_review": baseline_ids[:2],
    }
    return {"unit_id": ORIENTATION_UNIT_ID, "dimensions": dimensions}


def _scenario_coverage(scenario: dict[str, Any], pack: PackData) -> dict[str, Any]:
    scenario_id = str(scenario["id"])
    skills = pack.skills_for_scenario(scenario)
    contrast_id = pack.contrast_for_scenario(scenario, skills[:2])
    rubric = pack.rubric_for_scenario(scenario)
    question_ids = [
        str(question["id"])
        for question in scenario.get("comprehension_answers") or []
        if isinstance(question, dict) and question.get("id")
    ]
    branch_ids = [
        str(branch["id"])
        for branch in scenario.get("branches") or []
        if isinstance(branch, dict) and branch.get("id")
    ]
    sentence_ids = [str(identifier) for identifier in scenario.get("sentences") or []]
    dimensions = {
        "function": [scenario_id],
        "phonology": [*skills[:2], *([contrast_id] if contrast_id else [])],
        "lexicon": pack.lexicon_for_scenario(scenario),
        "construction": sentence_ids,
        "listening_speaking": [*question_ids, *branch_ids],
        "pragmatics": (
            [
                _dimension_name(dimension)
                for dimension in rubric.get("dimensions") or []
                if isinstance(dimension, dict) and _dimension_name(dimension)
            ]
            if rubric
            else []
        ),
        "strategies": [
            str(strategy)
            for strategy in scenario.get("input_pack", {}).get("repair_strategies") or []
        ],
        "assessment_review": [str(rubric["id"])] if rubric else [],
    }
    entry: dict[str, Any] = {"unit_id": f"unit-{scenario_id}", "dimensions": dimensions}
    gaps = {
        dimension: "源数据未提供可解析条目"
        for dimension, values in dimensions.items()
        if not values
    }
    if gaps:
        entry["gaps"] = gaps
    return entry


def _assessment_blueprint(
    scenario: dict[str, Any], activities: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    scenario_activities = [
        activity for activity in activities if activity.get("scenario_id") == scenario["id"]
    ]
    formative = [
        str(activity["id"])
        for activity in scenario_activities
        if activity["assessment_role"] in {"practice", "formative"}
    ]
    performance = [
        str(activity["id"])
        for activity in scenario_activities
        if activity["assessment_role"] == "summative"
    ]
    return {
        "unit_id": f"unit-{scenario['id']}",
        "formative": formative,
        "performance": performance,
        "delayed_review": list(REVIEW_DAYS),
    }


def build(documents: dict[str, dict[str, Any]]) -> dict[str, Any]:
    pack = PackData.from_documents(documents)
    units = [_orientation_unit(), *[_scenario_unit(scenario) for scenario in pack.scenarios]]
    lessons = [_orientation_lesson()]
    activities = _orientation_activities(pack)
    for scenario in pack.scenarios:
        lessons.extend(_scenario_lessons(scenario))
        activities.extend(_scenario_activities(scenario, pack))
    coverage = [
        _orientation_coverage(pack),
        *[_scenario_coverage(scenario, pack) for scenario in pack.scenarios],
    ]
    blueprint = [_assessment_blueprint(scenario, activities) for scenario in pack.scenarios]
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/curriculum.py",
        "scope": SCOPE,
        "principles": list(PRINCIPLES),
        "units": units,
        "lessons": lessons,
        "activities": activities,
        "coverage_matrix": coverage,
        "assessment_blueprint": blueprint,
    }


def _validate_identity(document: dict[str, Any], errors: list[str]) -> None:
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if document.get("generated_by") != "scripts/curriculum.py":
        errors.append("generated_by must be scripts/curriculum.py")
    for key in ("scope", "principles", "units", "lessons", "activities"):
        if key not in document:
            errors.append(f"missing root key: {key}")


def _validate_units_and_lessons(  # noqa: PLR0912
    document: dict[str, Any], pack: PackData, errors: list[str]
) -> None:
    units = _items(document, "units")
    lessons = _items(document, "lessons")
    unit_ids = [str(unit.get("id", "")) for unit in units]
    lesson_ids = [str(lesson.get("id", "")) for lesson in lessons]
    if len(unit_ids) != len(set(unit_ids)):
        errors.append("unit ids are not unique")
    if len(lesson_ids) != len(set(lesson_ids)):
        errors.append("lesson ids are not unique")
    expected_units = {
        ORIENTATION_UNIT_ID,
        *(f"unit-{identifier}" for identifier in pack.scenario_by_id),
    }
    if set(unit_ids) != expected_units:
        errors.append("units do not match the orientation + scenario set")
    for unit in units:
        unit_id = str(unit.get("id", "?"))
        scenario_id = unit.get("scenario_id")
        if scenario_id is None:
            if unit_id != ORIENTATION_UNIT_ID:
                errors.append(f"{unit_id}: only the orientation unit may have scenario_id null")
            continue
        scenario = pack.scenario_by_id.get(str(scenario_id))
        if scenario is None:
            errors.append(f"{unit_id}: unknown scenario_id {scenario_id}")
            continue
        if str(unit.get("can_do")) != str(scenario.get("can_do")):
            errors.append(f"{unit_id}: can_do does not match scenarios.yaml")
        if str(unit.get("title")) != str(scenario.get("name")):
            errors.append(f"{unit_id}: title does not match scenarios.yaml")
    unit_by_lesson: dict[str, list[dict[str, Any]]] = {}
    for lesson in lessons:
        unit_by_lesson.setdefault(str(lesson.get("unit_id")), []).append(lesson)
    for unit_id, unit_lessons in unit_by_lesson.items():
        if unit_id not in unit_ids:
            errors.append(f"lesson references unknown unit_id {unit_id}")
            continue
        orders = sorted(int(lesson.get("order", 0)) for lesson in unit_lessons)
        expected = [1] if unit_id == ORIENTATION_UNIT_ID else [1, 2, 3, 4, 5]
        if orders != expected:
            errors.append(f"{unit_id}: lesson orders are {orders}, expected {expected}")
        for lesson in unit_lessons:
            if not str(lesson.get("title", "")).strip():
                errors.append(f"{lesson.get('id')}: empty title")
            if not str(lesson.get("objective", "")).strip():
                errors.append(f"{lesson.get('id')}: empty objective")
    if len(lessons) != EXPECTED_LESSONS:
        errors.append(f"expected {EXPECTED_LESSONS} lessons, found {len(lessons)}")


def _validate_activity_fields(  # noqa: PLR0912, PLR0915
    activity: dict[str, Any], pack: PackData, errors: list[str]
) -> None:
    activity_id = str(activity.get("id", "?"))
    missing = [field for field in REQUIRED_ACTIVITY_FIELDS if field not in activity]
    if missing:
        errors.append(f"{activity_id}: missing fields {missing}")
        return
    if not str(activity["objective"]).strip():
        errors.append(f"{activity_id}: empty objective")
    if not str(activity["title"]).strip():
        errors.append(f"{activity_id}: empty title")
    if not str(activity["instruction"]).strip():
        errors.append(f"{activity_id}: empty instruction")
    if not str(activity["content"]).strip():
        errors.append(f"{activity_id}: empty content")
    if not str(activity["success_criterion"]).strip():
        errors.append(f"{activity_id}: empty success_criterion")
    if not isinstance(activity["materials"], list) or not activity["materials"]:
        errors.append(f"{activity_id}: materials must be a non-empty list")
    for field, allowed in (
        ("kind", KINDS),
        ("strand", STRANDS),
        ("assessment_role", ASSESSMENT_ROLES),
        ("recording", RECORDING),
        ("audio_requirement", AUDIO_REQUIREMENTS),
        ("audio_status", AUDIO_STATUSES),
    ):
        value = activity.get(field)
        if value not in allowed:
            errors.append(f"{activity_id}: {field} {value!r} is not allowed")
    if activity.get("recording") != "none" and activity.get("kind") not in {
        "guided_output",
        "scenario_task",
        "transfer",
    }:
        errors.append(f"{activity_id}: recording is only allowed on production/transfer activities")
    fallback = str(activity.get("fallback", ""))
    if activity.get("audio_status") != "available" and not fallback.strip():
        errors.append(f"{activity_id}: missing audio needs a non-empty fallback")
    materials = [str(reference) for reference in activity.get("materials") or []]
    identifiers = pack.material_ids()
    for reference in materials:
        namespace, separator, identifier = reference.partition(":")
        if not separator or namespace not in MATERIAL_KINDS:
            errors.append(f"{activity_id}: bad material reference {reference!r}")
            continue
        if identifier not in identifiers[namespace]:
            errors.append(f"{activity_id}: unresolved material {reference}")
    expected_status = derive_audio_status(materials, pack)
    if activity.get("audio_status") != expected_status:
        errors.append(
            f"{activity_id}: audio_status {activity.get('audio_status')!r} "
            f"does not match manifest-derived {expected_status!r}"
        )
    scenario_id = activity.get("scenario_id")
    if scenario_id is not None and str(scenario_id) not in pack.scenario_by_id:
        errors.append(f"{activity_id}: unknown scenario_id {scenario_id}")
    feedback_script_id = activity.get("feedback_script_id")
    if feedback_script_id is not None and str(feedback_script_id) not in pack.script_by_id:
        errors.append(f"{activity_id}: unresolved feedback_script_id {feedback_script_id}")
    practice_item_id = activity.get("practice_item_id")
    if practice_item_id is not None:
        if not str(practice_item_id).startswith("px-"):
            errors.append(f"{activity_id}: practice_item_id must be a PracticeItemId")
        elif str(practice_item_id) not in pack.practice_by_id:
            errors.append(f"{activity_id}: unresolved practice_item_id {practice_item_id}")
        else:
            target = pack.practice_target(str(practice_item_id))
            if target and not (
                target in pack.word_by_id
                or target in pack.sentence_by_id
                or target in pack.scenario_by_id
            ):
                errors.append(f"{activity_id}: practice target does not resolve: {target}")


def _validate_activities(
    document: dict[str, Any], pack: PackData, errors: list[str]
) -> None:
    activities = _items(document, "activities")
    lesson_ids = {str(lesson["id"]) for lesson in _items(document, "lessons")}
    activity_ids = [str(activity.get("id", "")) for activity in activities]
    if len(activity_ids) != len(set(activity_ids)):
        errors.append("activity ids are not unique")
    by_lesson: dict[str, list[dict[str, Any]]] = {}
    for activity in activities:
        _validate_activity_fields(activity, pack, errors)
        lesson_id = str(activity.get("lesson_id", ""))
        if lesson_id not in lesson_ids:
            errors.append(f"{activity.get('id')}: unknown lesson_id {lesson_id}")
        by_lesson.setdefault(lesson_id, []).append(activity)
    for lesson_id, lesson_activities in by_lesson.items():
        orders = sorted(int(activity.get("order", 0)) for activity in lesson_activities)
        if orders != list(range(1, len(lesson_activities) + 1)):
            errors.append(f"{lesson_id}: activity orders are {orders}")
    for lesson_id in lesson_ids:
        if lesson_id not in by_lesson:
            errors.append(f"{lesson_id}: has no activities")
    if all(activity.get("recording") == "required" for activity in activities):
        errors.append("recording must not be required for every activity")
    if not any(activity.get("recording") != "none" for activity in activities):
        errors.append("at least one production activity should offer recording")


def _validate_coverage(  # noqa: PLR0912
    document: dict[str, Any], pack: PackData, errors: list[str]
) -> None:
    entries = _items(document, "coverage_matrix")
    unit_ids = {str(unit["id"]) for unit in _items(document, "units")}
    if {str(entry.get("unit_id")) for entry in entries} != unit_ids:
        errors.append("coverage_matrix must name every unit exactly once")
    identifiers = pack.material_ids()
    allowed = {
        "function": identifiers["scenario"] | identifiers["baseline"],
        "phonology": identifiers["skill"] | identifiers["contrast"],
        "lexicon": pack.lexicon_ids(),
        "construction": identifiers["sentence"],
        "listening_speaking": identifiers["question"] | identifiers["branch"],
        "pragmatics": pack.pragmatic_ids(),
        "strategies": pack.strategy_ids(),
        "assessment_review": identifiers["rubric"] | identifiers["baseline"] | set(REVIEW_DAYS),
    }
    for entry in entries:
        unit_id = str(entry.get("unit_id"))
        dimensions = entry.get("dimensions")
        if not isinstance(dimensions, dict):
            errors.append(f"{unit_id}: coverage dimensions must be a mapping")
            continue
        gaps: dict[str, str] = (
            entry["gaps"] if isinstance(entry.get("gaps"), dict) else {}
        )
        for dimension in COVERAGE_DIMENSIONS:
            values = dimensions.get(dimension)
            if not isinstance(values, list):
                errors.append(f"{unit_id}: coverage {dimension} must be a list")
                continue
            if not values and dimension not in gaps:
                errors.append(f"{unit_id}: coverage {dimension} is empty without a gap note")
            for value in values:
                if str(value) not in allowed[dimension]:
                    errors.append(f"{unit_id}: unresolved coverage {dimension} id {value}")
    activity_ids = {str(activity["id"]) for activity in _items(document, "activities")}
    activity_units = {
        str(activity["id"]): str(activity["lesson_id"])
        for activity in _items(document, "activities")
    }
    lesson_units = {
        str(lesson["id"]): str(lesson["unit_id"]) for lesson in _items(document, "lessons")
    }
    blueprint = _items(document, "assessment_blueprint")
    scenario_units = {
        str(unit["id"]) for unit in _items(document, "units") if unit.get("scenario_id") is not None
    }
    if {str(entry.get("unit_id")) for entry in blueprint} != scenario_units:
        errors.append("assessment_blueprint must name every scenario unit exactly once")
    for entry in blueprint:
        unit_id = str(entry.get("unit_id"))
        for key in ("formative", "performance"):
            values = entry.get(key)
            if not isinstance(values, list) or not values:
                errors.append(f"{unit_id}: blueprint {key} must be non-empty")
                continue
            for activity_id in values:
                if str(activity_id) not in activity_ids:
                    errors.append(f"{unit_id}: blueprint {key} has unknown activity {activity_id}")
                elif lesson_units.get(activity_units.get(str(activity_id), "")) != unit_id:
                    errors.append(f"{unit_id}: blueprint {key} activity is in another unit")
        if list(entry.get("delayed_review") or []) != list(REVIEW_DAYS):
            errors.append(f"{unit_id}: delayed_review must be the Day 1/3/7/30 hints")


def validate(
    document: dict[str, Any], documents: dict[str, dict[str, Any]]
) -> list[str]:
    errors: list[str] = []
    pack = PackData.from_documents(documents)
    _validate_identity(document, errors)
    _validate_units_and_lessons(document, pack, errors)
    _validate_activities(document, pack, errors)
    _validate_coverage(document, pack, errors)
    return errors


def render(document: dict[str, Any]) -> str:
    return str(yaml.safe_dump(document, allow_unicode=True, sort_keys=True))


def write(document: dict[str, Any], path: Path = OUTPUT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(document), encoding="utf-8")


def load_curriculum(path: Path = OUTPUT) -> dict[str, Any]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise CurriculumError(f"not a mapping: {path}")
    return document


def practice_target_id(practice_item_id: str | None, pack: PackData) -> str:
    return pack.practice_target(practice_item_id)


def _escape_tsv(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def _render_tsv(header: str, rows: Sequence[Sequence[str]]) -> str:
    lines = [header]
    lines.extend("\t".join(_escape_tsv(str(value)) for value in row) for row in rows)
    return "\n".join(lines) + "\n"


def _summarize_audio(statuses: Sequence[str]) -> str:
    values = set(statuses)
    if not values:
        return "missing"
    if values == {"available"}:
        return "available"
    if values <= {"synthetic_only"}:
        return "synthetic_only"
    if values <= {"synthetic_only", "missing"}:
        return "synthetic_only" if "synthetic_only" in values else "missing"
    return "partial"


def lessons_rows(document: dict[str, Any]) -> list[list[str]]:
    activities = _items(document, "activities")
    rows: list[list[str]] = []
    for unit in _items(document, "units"):
        unit_id = str(unit["id"])
        unit_lessons = sorted(
            (lesson for lesson in _items(document, "lessons") if lesson.get("unit_id") == unit_id),
            key=lambda lesson: int(lesson.get("order", 0)),
        )
        for lesson in unit_lessons:
            lesson_activities = [
                activity for activity in activities if activity.get("lesson_id") == lesson["id"]
            ]
            status = _summarize_audio(
                [str(activity.get("audio_status")) for activity in lesson_activities]
            )
            rows.append(
                [
                    unit_id,
                    str(unit.get("title", "")),
                    str(unit.get("scenario_id") or ""),
                    str(unit.get("can_do", "")),
                    str(lesson["id"]),
                    str(lesson.get("order", "")),
                    str(lesson.get("title", "")),
                    str(lesson.get("objective", "")),
                    status,
                ]
            )
    return rows


def activities_rows(
    document: dict[str, Any], pack: PackData
) -> list[list[str]]:
    lesson_order = {
        str(lesson["id"]): (index, int(lesson.get("order", 0)))
        for index, lesson in enumerate(_items(document, "lessons"))
    }
    activities = sorted(
        _items(document, "activities"),
        key=lambda activity: (
            lesson_order.get(str(activity.get("lesson_id")), (0, 0)),
            int(activity.get("order", 0)),
            str(activity.get("id", "")),
        ),
    )
    rows: list[list[str]] = []
    for activity in activities:
        practice_item_id = activity.get("practice_item_id")
        rows.append(
            [
                str(activity["id"]),
                str(activity["lesson_id"]),
                str(activity["order"]),
                str(activity["kind"]),
                str(activity["strand"]),
                str(activity["objective"]),
                str(activity["title"]),
                str(activity["instruction"]),
                str(activity["content"]),
                ",".join(str(reference) for reference in activity["materials"]),
                str(activity["success_criterion"]),
                str(activity.get("feedback_script_id") or ""),
                str(activity["assessment_role"]),
                str(activity["recording"]),
                str(activity["audio_requirement"]),
                str(activity["audio_status"]),
                str(activity["fallback"]),
                str(practice_item_id or ""),
                practice_target_id(
                    str(practice_item_id) if practice_item_id else None, pack
                ),
                str(activity.get("scenario_id") or ""),
            ]
        )
    return rows


def lessons_text(document: dict[str, Any]) -> str:
    return _render_tsv(LESSONS_HEADER, lessons_rows(document))


def activities_text(document: dict[str, Any], pack: PackData) -> str:
    return _render_tsv(ACTIVITIES_HEADER, activities_rows(document, pack))


def _check_output(path: Path, text: str) -> bool:
    if not path.is_file():
        print(f"error: {path} is missing; run scripts/curriculum.py")
        return False
    if path.read_text(encoding="utf-8") != text:
        print(f"error: {path} is stale; run scripts/curriculum.py")
        return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--data", type=Path, default=DATA)
    args = parser.parse_args(argv)
    try:
        documents = load_documents(args.data)
        document = build(documents)
    except (OSError, CurriculumError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    errors = validate(document, documents)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.check:
        if not _check_output(args.out, render(document)):
            return 1
        print(
            f"ok: {len(document['units'])} units, {len(document['lessons'])} lessons, "
            f"{len(document['activities'])} activities"
        )
        return 0
    write(document, args.out)
    print(f"ok: wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
