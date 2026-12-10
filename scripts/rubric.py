"""Build the scenario rubrics and their 0-3 exemplars (P19).

PR17 / LC6 / docs/22-sla-intelligibility.md section 7:

* Four weighted dimensions: task completion 0.4, production
  intelligibility 0.3, fluency 0.2, politeness 0.1. The weights sum to
  1.0 and must match ``scenarios.yaml`` exactly.
* Every dimension has 0-3 level descriptors and at least one text
  exemplar per level. Rubrics are versioned with the scenarios.
* ``production_intelligibility`` records what a listener actually
  recovered (transcription / fact answer). ``comprehensibility`` is a
  separate 0-3 effort scale and is never merged into that dimension.
* can-do uses the short-board rule: a missing task or unintelligible
  key content is not averaged away.

Scoring is human; this module only ships the instrument.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "packs" / "shanghainese" / "data"
OUTPUT = DATA / "rubrics.yaml"
SCENARIOS = DATA / "scenarios.yaml"

DIMENSIONS = (
    "task_completion",
    "production_intelligibility",
    "fluency",
    "politeness",
)
WEIGHTS = {
    "task_completion": 0.4,
    "production_intelligibility": 0.3,
    "fluency": 0.2,
    "politeness": 0.1,
}
LEVELS = (0, 1, 2, 3)
WEIGHT_TOLERANCE = 1e-9

DIMENSION_LABELS = {
    "task_completion": "任务完成",
    "production_intelligibility": "产出可懂度",
    "fluency": "流利度",
    "politeness": "得体",
}

# 0-3 descriptors from docs/24-learning-loop.md LC6.1.
DESCRIPTORS: dict[str, tuple[str, str, str, str]] = {
    "task_completion": (
        "未完成",
        "完成部分信息",
        "完成主要目的",
        "完成且能应对新回应",
    ),
    "production_intelligibility": (
        "关键内容无法转写或事实回答",
        "只能恢复零散关键词，主要意图未恢复",
        "主要内容可转写/回答，少量非关键遗漏",
        "关键内容全部恢复，意图明确",
    ),
    "fluency": (
        "无法成句",
        "多次长停顿",
        "有停顿但不影响任务",
        "在目标时限内完成，修复不阻塞任务",
    ),
    "politeness": (
        "明显冒犯或错场合",
        "基本礼貌但生硬",
        "合适",
        "自然，符合关系",
    ),
}

# Separate effort scale (docs/26-learning-pilot.md LP6): 0 = very
# effortful, 3 = effortless. Never folded into intelligibility.
COMPREHENSIBILITY_SCALE = (
    {"level": 0, "descriptor": "非常费力"},
    {"level": 1, "descriptor": "费力"},
    {"level": 2, "descriptor": "较轻松"},
    {"level": 3, "descriptor": "轻松"},
)

# One text exemplar per level, per scenario. Written as what a rater
# would actually hear/see, not as a score recipe.
EXEMPLARS: dict[str, dict[int, str]] = {
    "sc0001": {
        0: "只说「果汁」，没有量词也没有价格确认。",
        1: "说「一杯果汁」但听者只恢复「果汁」，价格没有确认。",
        2: "说「我要一杯果汁」，价格复述后点头确认。",
        3: "说「我要一杯果汁」；听到「一杯四块」后回答「好，谢谢侬」。",
    },
    "sc0002": {
        0: "沉默或只说「王」。",
        1: "说「王明」，职业没有说清。",
        2: "说「我是王明，我是司机」，名字与职业都可恢复。",
        3: "说「我是王明，我是司机」；对方认错时回答「勿是，我是司机」。",
    },
    "sc0003": {
        0: "只说「厕所」，没有问句。",
        1: "说「厕所勒阿里」，但听者需要重复两遍才恢复。",
        2: "说「请问，厕所勒阿里」，方向「前边」复述正确。",
        3: "问路后复述「勒前边」，并追问「是前边伐」确认。",
    },
    "sc0004": {
        0: "只说「苹果」，没有问价也没有数量。",
        1: "问「苹果几钿」，但数量说不清。",
        2: "问价后说「我要三个苹果」，价格复述正确。",
        3: "问价、说数量，并回答「好，三个苹果，谢谢侬」。",
    },
    "sc0005": {
        0: "没有道歉，或场合明显不对。",
        1: "说「对勿起」但没带称呼，听者不确定对谁说。",
        2: "说「老师，对勿起」，对方接受后道谢。",
        3: "说「老师，对勿起」；对方说「勿要紧」后回答「谢谢侬，我明朝早到」。",
    },
    "sc0006": {
        0: "直接走开，没有道别。",
        1: "说「再会」，但没有约定下次。",
        2: "说「老师，再会」，并回答「明朝会」。",
        3: "说「老师，再会」；对方说「侬慢走」后回答「好，明朝会」。",
    },
}

RUBRIC_IDS = {
    "sc0001": "rb-drink-001",
    "sc0002": "rb-intro-001",
    "sc0003": "rb-directions-001",
    "sc0004": "rb-shopping-001",
    "sc0005": "rb-thanks-001",
    "sc0006": "rb-farewell-001",
}

CONDITIONS = {
    "speaker_familiarity": "familiar | unfamiliar",
    "speech_rate": "normal | slowed",
    "max_replays": 1,
    "preparation_ms": 0,
    "support_visible": False,
    "note": (
        "延迟迁移至少在无字幕、无示范、换载体条件下测一次；"
        "熟悉度、语速、重播次数、准备时间逐次记录。"
    ),
}

SEPARATION = {
    "intelligibility": "听者实际恢复的转写或事实回答；按冻结的答案键判定，不用费力感替代。",
    "comprehensibility": "听完后、看答案前的 0-3 费力评分；单独记录，不并入可懂度。",
    "note": "两者分别留证，也不与任务完成加权分合成一个分数。",
}

CAN_DO_RULE = {
    "kind": "short_board",
    "must_pass": "task_completion",
    "note": (
        "任务未完成或关键内容不可懂即不通过；平均分不能抵消短板。"
        "Comprehend 与 RepairRespond 证据另列。"
    ),
}


class RubricError(ValueError):
    """Raised when a rubric document breaks its contract."""


def _levels(dimension: str) -> list[dict[str, Any]]:
    return [
        {"level": level, "descriptor": descriptor}
        for level, descriptor in zip(LEVELS, DESCRIPTORS[dimension], strict=True)
    ]


def _exemplars(scenario: str) -> list[dict[str, Any]]:
    return [
        {"level": level, "text": EXEMPLARS[scenario][level], "kind": "text"}
        for level in LEVELS
    ]


def _rubric(scenario: Mapping[str, Any]) -> dict[str, Any]:
    scenario_id = str(scenario["id"])
    return {
        "id": RUBRIC_IDS[scenario_id],
        "scenario": scenario_id,
        "dimensions": [
            {"name": dimension, "label": DIMENSION_LABELS[dimension],
             "weight": WEIGHTS[dimension], "levels": _levels(dimension)}
            for dimension in DIMENSIONS
        ],
        "exemplars": _exemplars(scenario_id),
        "conditions": dict(CONDITIONS),
        "separation": dict(SEPARATION),
        "comprehensibility_scale": [dict(item) for item in COMPREHENSIBILITY_SCALE],
        "can_do_rule": dict(CAN_DO_RULE),
    }


def build(scenarios: Mapping[str, Any]) -> dict[str, Any]:
    """Assemble ``rubrics.yaml`` from the scenario list."""
    items = scenarios.get("scenarios")
    if not isinstance(items, list) or not items:
        raise RubricError("scenarios.yaml has no scenarios")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/rubric.py",
        "rubrics": [_rubric(scenario) for scenario in items],
    }


def build_from_reference(path: Path = SCENARIOS) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return build(data)


def _validate_weights(rubric: dict[str, Any], errors: list[str]) -> None:
    rubric_id = str(rubric.get("id", ""))
    weights = {dimension["name"]: dimension["weight"] for dimension in rubric["dimensions"]}
    if set(weights) != set(DIMENSIONS):
        errors.append(f"{rubric_id}: dimensions {sorted(weights)} != {sorted(DIMENSIONS)}")
    total = sum(weights.values())
    if abs(total - 1.0) > WEIGHT_TOLERANCE:
        errors.append(f"{rubric_id}: weight sum {total} != 1.0")
    for name, weight in WEIGHTS.items():
        if weights.get(name) != weight:
            errors.append(f"{rubric_id}: {name} weight {weights.get(name)} != {weight}")


def _validate_levels(rubric: dict[str, Any], errors: list[str]) -> None:
    rubric_id = str(rubric.get("id", ""))
    for dimension in rubric["dimensions"]:
        levels = [entry.get("level") for entry in dimension.get("levels", [])]
        if levels != list(LEVELS):
            errors.append(f"{rubric_id}: {dimension['name']} levels {levels} != {list(LEVELS)}")
        for entry in dimension.get("levels", []):
            if not entry.get("descriptor"):
                errors.append(f"{rubric_id}: {dimension['name']} level {entry.get('level')} empty")


def _validate_exemplars(rubric: dict[str, Any], errors: list[str]) -> None:
    rubric_id = str(rubric.get("id", ""))
    exemplars = rubric.get("exemplars") or []
    levels = sorted(entry.get("level") for entry in exemplars)
    if levels != list(LEVELS):
        errors.append(f"{rubric_id}: exemplar levels {levels} != {list(LEVELS)}")
    for entry in exemplars:
        if not entry.get("text"):
            errors.append(f"{rubric_id}: empty exemplar at level {entry.get('level')}")


def _validate_conditions(rubric: dict[str, Any], errors: list[str]) -> None:
    rubric_id = str(rubric.get("id", ""))
    conditions = rubric.get("conditions") or {}
    for key in CONDITIONS:
        if key not in conditions:
            errors.append(f"{rubric_id}: conditions missing {key}")
    if conditions.get("support_visible") is not False:
        errors.append(f"{rubric_id}: supports must be hidden for the test condition")
    if conditions.get("max_replays") != 1:
        errors.append(f"{rubric_id}: max_replays must be 1")


def _validate_separation(rubric: dict[str, Any], errors: list[str]) -> None:
    rubric_id = str(rubric.get("id", ""))
    separation = rubric.get("separation") or {}
    if not separation.get("intelligibility") or not separation.get("comprehensibility"):
        errors.append(f"{rubric_id}: intelligibility and comprehensibility must be separate")
    scale = [item.get("level") for item in rubric.get("comprehensibility_scale") or []]
    if scale != list(LEVELS):
        errors.append(f"{rubric_id}: comprehensibility scale {scale} != {list(LEVELS)}")
    rule = rubric.get("can_do_rule") or {}
    if rule.get("kind") != "short_board":
        errors.append(f"{rubric_id}: can_do_rule must be short_board")


def validate(document: Mapping[str, Any], scenarios: Mapping[str, Any]) -> list[str]:
    """Return contract violations; an empty list means valid."""
    errors: list[str] = []
    rubrics = document.get("rubrics")
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append("rubrics: schema_version must be 1")
    if not isinstance(rubrics, list):
        return [*errors, "rubrics: missing list"]
    declared = scenarios.get("scenarios") or []
    expected = {str(scenario["id"]) for scenario in declared}
    seen: set[str] = set()
    for rubric in rubrics:
        rubric_id = str(rubric.get("id", ""))
        if rubric_id in seen:
            errors.append(f"{rubric_id}: duplicate rubric id")
        seen.add(rubric_id)
        scenario_id = str(rubric.get("scenario", ""))
        if scenario_id not in expected:
            errors.append(f"{rubric_id}: unknown scenario {scenario_id!r}")
        _validate_weights(rubric, errors)
        _validate_levels(rubric, errors)
        _validate_exemplars(rubric, errors)
        _validate_conditions(rubric, errors)
        _validate_separation(rubric, errors)
    missing = expected - {str(rubric.get("scenario")) for rubric in rubrics}
    if missing:
        errors.append(f"rubrics: scenarios without a rubric {sorted(missing)}")
    errors.extend(_validate_scenario_weights(rubrics, declared))
    return errors


def _validate_scenario_weights(
    rubrics: list[dict[str, Any]], scenarios: Sequence[dict[str, Any]]
) -> list[str]:
    errors: list[str] = []
    by_scenario = {str(rubric.get("scenario")): rubric for rubric in rubrics}
    for scenario in scenarios:
        scenario_id = str(scenario["id"])
        declared = {
            str(item["dimension"]): item["weight"] for item in scenario.get("rubric", [])
        }
        if abs(sum(declared.values()) - 1.0) > WEIGHT_TOLERANCE:
            errors.append(f"{scenario_id}: scenario rubric weights do not sum to 1.0")
        rubric = by_scenario.get(scenario_id)
        if rubric is None:
            continue
        weights = {
            str(dimension["name"]): dimension["weight"]
            for dimension in rubric["dimensions"]
        }
        if weights != declared:
            errors.append(f"{scenario_id}: rubric weights differ from scenarios.yaml")
    return errors


def write(document: Mapping[str, Any], path: Path = OUTPUT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(dict(document), allow_unicode=True, sort_keys=True), encoding="utf-8"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--scenarios", type=Path, default=SCENARIOS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        scenarios_doc: dict[str, Any] = yaml.safe_load(
            args.scenarios.read_text(encoding="utf-8")
        )
        document = build(scenarios_doc)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    errors = validate(document, scenarios_doc)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.check:
        print(f"ok: {len(document['rubrics'])} rubrics, weights sum to 1.0")
        return 0
    write(document, args.out)
    print(f"ok: wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
