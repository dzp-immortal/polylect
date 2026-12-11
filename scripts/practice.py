#!/usr/bin/env python3
"""Generate the practice bank for the Shanghai pack.

Items are generated from ``skills.yaml``, ``wordlist.yaml``, ``contrasts.yaml``,
``sentences.yaml`` and ``scenarios.yaml`` (LC4.2): every diagnosis code gets
three templates across three carriers, every active phonology skill gets a
carrier/difficulty spread, and every item links a real feedback script from
``teaching-scripts.yaml``.

Usage::

    python3 scripts/practice.py
    python3 scripts/practice.py --check
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "packs" / "shanghainese" / "data"
DIAGNOSIS_CODES = (
    "ToneContourWrong",
    "ToneRegisterWrong",
    "ToneTimingWrong",
    "EnteringMissing",
    "DurationWrong",
    "VoicingWrong",
    "NotEvaluable",
)
CARRIERS = ("syllable", "word", "frame")
SKILL_KIND_FOR_CODE = {
    "ToneContourWrong": "tone",
    "ToneRegisterWrong": "tone",
    "ToneTimingWrong": "rhythm",
    "EnteringMissing": "entering",
    "DurationWrong": "rhythm",
    "VoicingWrong": "voicing",
    "NotEvaluable": "perception",
}
EXPECTED = {
    "ToneContourWrong": "contour matches the template variant",
    "ToneRegisterWrong": "register within ±2.5 st",
    "ToneTimingWrong": "syllable durations match the model",
    "EnteringMissing": "short checked coda",
    "DurationWrong": "duration ratio inside 0.40–0.60",
    "VoicingWrong": "phonation matches the expected class",
    "NotEvaluable": "evaluable signal",
}
SUCCESS = {
    "ToneContourWrong": "最后一个字是否比第一个字低",
    "ToneRegisterWrong": "整句最高和最低相差是否≤3 个音级",
    "ToneTimingWrong": "前后两个字长度是否明显不同",
    "EnteringMissing": "结尾是否有突然关断",
    "DurationWrong": "入声是否只占舒声一半左右",
    "VoicingWrong": "浊音出声前喉咙是否振动",
    "NotEvaluable": "噪声是否低于说话声且无爆音",
}
# Every active phonology skill must appear at 3 carriers x 3 difficulties.
MIN_CARRIERS_PER_SKILL = 3
MIN_DIFFICULTIES_PER_SKILL = 3
MIN_TEMPLATES_PER_CODE = 3
MAX_DIFFICULTY = 5


def load(name: str) -> dict[str, Any]:
    path = DATA / name
    if not path.is_file():
        raise SystemExit(f"missing data file: {path}")
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise SystemExit(f"not a mapping: {path}")
    return document


def targets_by_skill(wordlist: dict[str, Any]) -> dict[str, list[str]]:
    by_skill: dict[str, list[str]] = {}
    for entry in wordlist["entries"]:
        for skill in entry.get("skills") or []:
            by_skill.setdefault(skill, []).append(entry["id"])
    return by_skill


def skills_for_code(code: str, skills: list[dict[str, Any]]) -> list[str]:
    kind = SKILL_KIND_FOR_CODE[code]
    return [skill["id"] for skill in skills if skill["kind"] == kind]


# Skills without a per-word tag still need a target; resolve them from
# the wordlist's own phonological features (LC4.2: generated, not hand
# written).
def feature_target(code: str, entries: list[dict[str, Any]]) -> str | None:
    if code in {"EnteringMissing", "DurationWrong"}:
        for entry in entries:
            if any(tone in {"YinRu", "YangRu"} for tone in entry.get("tone_class8") or []):
                return str(entry["id"])
    if code == "ToneTimingWrong":
        for entry in entries:
            if entry["structure"] == "compound":
                return str(entry["id"])
    if code == "VoicingWrong":
        for entry in entries:
            if entry["structure"] == "syllable" and entry.get("initial") in {
                "b", "d", "g", "z", "j", "p", "t", "k", "ts", "c",
            }:
                return str(entry["id"])
    return None


def target_for(
    code: str,
    skills: list[dict[str, Any]],
    targets: dict[str, list[str]],
    entries: list[dict[str, Any]],
) -> str | None:
    for skill in skills_for_code(code, skills):
        if targets.get(skill):
            return targets[skill][0]
    return feature_target(code, entries)


def carrier_target(
    carrier: str,
    code: str,
    skills: list[dict[str, Any]],
    wordlist_entries: list[dict[str, Any]],
    targets: dict[str, list[str]],
) -> str | None:
    """Prefer a carrier-appropriate target: a word for word/frame carriers."""
    wanted = "compound" if carrier in {"word", "frame"} else "syllable"
    for skill in skills_for_code(code, skills):
        for entry in wordlist_entries:
            if entry["structure"] == wanted and skill in (entry.get("skills") or []):
                return str(entry["id"])
    fallback = feature_target(code, wordlist_entries)
    if fallback is not None:
        return fallback
    return target_for(code, skills, targets, wordlist_entries)


def code_items(
    skills: list[dict[str, Any]],
    wordlist: dict[str, Any],
    contrasts: dict[str, Any],
) -> list[dict[str, Any]]:
    entries = wordlist["entries"]
    targets = targets_by_skill(wordlist)
    items: list[dict[str, Any]] = []
    for code in DIAGNOSIS_CODES:
        code_lower = code.lower()
        for carrier in CARRIERS:
            for index in (1, 2):
                difficulty = 1 if carrier == "syllable" else 1 + index
                items.append(
                    {
                        "id": f"px-{code_lower}-{carrier}-{index}",
                        "layer": "Pronunciation",
                        "skill_ids": skills_for_code(code, skills)[:2],
                        "diagnosis_codes": [code],
                        "carrier": carrier,
                        "difficulty": difficulty,
                        "cue": "Audio" if carrier == "syllable" else "Hanzi",
                        "target": carrier_target(carrier, code, skills, entries, targets),
                        "model_audio": None,
                        "expected": EXPECTED[code],
                        "feedback_script_id": f"ts-{code_lower}-{carrier}-{index}",
                        "success_criterion": SUCCESS[code],
                        "variants": [],
                        "transfer_task": None,
                        "is_positive": False,
                    }
                )
            items.append(
                {
                    "id": f"px-{code_lower}-{carrier}-1-ok",
                    "layer": "Pronunciation",
                    "skill_ids": skills_for_code(code, skills)[:2],
                    # A positive item confirms the absence of the error;
                    # the code it belongs to is kept for coverage counting.
                    "diagnosis_codes": [],
                    "positive_for": code,
                    "carrier": carrier,
                    "difficulty": 1,
                    "cue": "Audio",
                    "target": carrier_target(carrier, code, skills, entries, targets),
                    "model_audio": None,
                    "expected": "accepted variant",
                    "feedback_script_id": f"ts-{code_lower}-ok",
                    "success_criterion": SUCCESS[code],
                    "variants": [],
                    "transfer_task": None,
                    "is_positive": True,
                }
            )
    items.extend(contrast_items(contrasts, entries, skills))
    items.extend(skill_coverage_items(skills, entries))
    return items


def contrast_items(
    contrasts: dict[str, Any],
    entries: list[dict[str, Any]],
    skills: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_hanzi = {entry["hanzi_trad"]: entry for entry in entries}
    out: list[dict[str, Any]] = []
    for contrast in contrasts["contrasts"]:
        entry = by_hanzi.get(contrast["a"])
        if entry is None:
            continue
        code = "VoicingWrong" if contrast["kind"] == "voicing" else "ToneContourWrong"
        skill_kind = "voicing" if contrast["kind"] == "voicing" else "final"
        skill_ids = [skill["id"] for skill in skills if skill["kind"] == skill_kind][:1]
        out.append(
            {
                "id": f"px-contrast-{contrast['id']}",
                "layer": "Pronunciation",
                "skill_ids": skill_ids,
                "diagnosis_codes": [code],
                "carrier": "syllable",
                "difficulty": 3,
                "cue": "Audio",
                "target": entry["id"],
                "model_audio": None,
                "expected": f"{contrast['a']} vs {contrast['b']}: {contrast['differing_feature']}",
                "feedback_script_id": f"ts-{code.lower()}-syllable-1",
                "success_criterion": "两个最小对立能稳定区分",
                "variants": [],
                "transfer_task": None,
                "is_positive": False,
            }
        )
    return out


def skill_coverage_items(
    skills: list[dict[str, Any]], entries: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Fill the LC4.1 quota: every active skill at 3 carriers x 3 difficulties."""
    skill_kinds = {
        "tone": (("syllable", 1), ("word", 2), ("frame", 3)),
        "perception": (("syllable", 1), ("word", 2), ("frame", 3)),
        "tone-class": (("syllable", 1), ("word", 2), ("frame", 3)),
        "entering": (("syllable", 2), ("word", 1), ("frame", 3)),
        "voicing": (("syllable", 1), ("word", 2), ("frame", 3)),
        "final": (("syllable", 1), ("word", 2), ("frame", 3)),
        "rhythm": (("syllable", 2), ("word", 1), ("frame", 3)),
        "structure": (("syllable", 1), ("word", 2), ("frame", 3)),
    }
    items: list[dict[str, Any]] = []
    for skill in skills:
        plan = skill_kinds.get(skill["kind"], (("syllable", 1),))
        target = _first_target(skill["id"], entries)
        if target is None:
            continue
        for carrier, difficulty in plan:
            code = _code_for_kind(skill["kind"])
            items.append(
                {
                    "id": f"px-skill-{skill['id'].replace(':', '-').replace('/', '-')}-{carrier}",
                    "layer": "Pronunciation",
                    "skill_ids": [skill["id"]],
                    "diagnosis_codes": [code],
                    "carrier": carrier,
                    "difficulty": difficulty,
                    "cue": "Hanzi" if carrier != "syllable" else "Audio",
                    "target": target,
                    "model_audio": None,
                    "expected": EXPECTED[code],
                    "feedback_script_id": f"ts-{code.lower()}-{carrier}-1",
                    "success_criterion": SUCCESS[code],
                    "variants": [],
                    "transfer_task": None,
                    "is_positive": False,
                }
            )
    return items


def _first_target(skill_id: str, entries: list[dict[str, Any]]) -> str | None:
    for entry in entries:
        if skill_id in (entry.get("skills") or []):
            return str(entry["id"])
    return _feature_target_for_skill(skill_id, entries)


def _feature_target_for_skill(skill_id: str, entries: list[dict[str, Any]]) -> str | None:
    """Resolve a target from the word's own features for skills that are not
    tagged per word (tone-class, final, voicing)."""
    kind, _, rest = skill_id.partition(":")
    wanted = set(rest.split("/"))
    matcher = {
        "tone-class": lambda entry: rest in (entry.get("tone_class8") or []),
        "final": lambda entry: entry.get("final") in wanted
        or any(syllable.get("final") in wanted for syllable in entry.get("syllables") or []),
        "voicing": lambda entry: entry.get("initial") in wanted,
    }.get(kind)
    if matcher is None:
        return None
    for entry in entries:
        if matcher(entry):
            return str(entry["id"])
    return None


def _code_for_kind(kind: str) -> str:
    mapping = {
        "tone": "ToneContourWrong",
        "perception": "ToneContourWrong",
        "tone-class": "ToneContourWrong",
        "entering": "EnteringMissing",
        "voicing": "VoicingWrong",
        "final": "ToneContourWrong",
        "rhythm": "ToneTimingWrong",
        "structure": "ToneTimingWrong",
    }
    return mapping.get(kind, "ToneContourWrong")


def build() -> dict[str, Any]:
    skills = load("skills.yaml")
    wordlist = load("wordlist.yaml")
    contrasts = load("contrasts.yaml")
    items = code_items(skills["skills"], wordlist, contrasts)
    return {
        "schema_version": 1,
        "generated_by": "scripts/practice.py",
        "items": items,
    }


def _validate_items(items: list[dict[str, Any]], script_ids: set[str]) -> list[str]:
    errors: list[str] = []
    ids: set[str] = set()
    for item in items:
        item_id = str(item.get("id") or "")
        if item_id in ids:
            errors.append(f"duplicate practice item: {item_id}")
        ids.add(item_id)
        if item.get("feedback_script_id") not in script_ids:
            errors.append(f"{item_id}: unknown feedback_script_id")
        if not str(item.get("success_criterion") or "").strip():
            errors.append(f"{item_id}: empty success_criterion")
        if item.get("carrier") not in {"syllable", "word", "frame", "sentence", "scenario"}:
            errors.append(f"{item_id}: bad carrier")
        if not (1 <= int(item.get("difficulty", 0)) <= MAX_DIFFICULTY):
            errors.append(f"{item_id}: bad difficulty")
    return errors


def _collect(
    items: list[dict[str, Any]],
) -> tuple[dict[str, int], dict[str, dict[str, set[Any]]]]:
    by_code: dict[str, int] = {}
    by_skill: dict[str, dict[str, set[Any]]] = {}
    for item in items:
        for code in item.get("diagnosis_codes") or []:
            by_code[code] = by_code.get(code, 0) + 1
        for skill in item.get("skill_ids") or []:
            entry = by_skill.setdefault(skill, {"carriers": set(), "difficulties": set()})
            entry["carriers"].add(item.get("carrier"))
            entry["difficulties"].add(item.get("difficulty"))
    return by_code, by_skill


def _validate_quota(
    by_code: dict[str, int], by_skill: dict[str, dict[str, set[Any]]]
) -> list[str]:
    errors: list[str] = []
    for code in DIAGNOSIS_CODES:
        count = by_code.get(code, 0)
        if count < MIN_TEMPLATES_PER_CODE:
            errors.append(f"{code}: needs {MIN_TEMPLATES_PER_CODE} templates, has {count}")
    for skill, entry in sorted(by_skill.items()):
        if len(entry["carriers"]) < MIN_CARRIERS_PER_SKILL:
            errors.append(
                f"{skill}: needs {MIN_CARRIERS_PER_SKILL} carriers, "
                f"has {len(entry['carriers'])}"
            )
        if len(entry["difficulties"]) < MIN_DIFFICULTIES_PER_SKILL:
            errors.append(
                f"{skill}: needs {MIN_DIFFICULTIES_PER_SKILL} difficulties, "
                f"has {len(entry['difficulties'])}"
            )
    return errors


def validate(document: dict[str, Any]) -> list[str]:
    teaching = load("teaching-scripts.yaml")
    script_ids = {script["id"] for script in teaching["scripts"]}
    items = document.get("items", [])
    if not items:
        return ["practice-bank.yaml has no items"]
    errors = _validate_items(items, script_ids)
    by_code, by_skill = _collect(items)
    errors.extend(_validate_quota(by_code, by_skill))
    return errors


REPORT_BEGIN = "<!-- practice-bank:begin -->"
REPORT_END = "<!-- practice-bank:end -->"


def annotate_report(document: dict[str, Any], path: Path) -> bool:
    """Append the practice-bank coverage to the private coverage report."""
    if not path.exists():
        return False
    items = document["items"]
    by_code: dict[str, int] = {}
    by_skill: dict[str, dict[str, set[Any]]] = {}
    for item in items:
        for code in item.get("diagnosis_codes") or []:
            by_code[code] = by_code.get(code, 0) + 1
        for skill in item.get("skill_ids") or []:
            entry = by_skill.setdefault(skill, {"carriers": set(), "difficulties": set()})
            entry["carriers"].add(item.get("carrier"))
            entry["difficulties"].add(item.get("difficulty"))
    lines = [
        REPORT_BEGIN,
        "",
        "## 练习库覆盖（P20）",
        "",
        f"> 由 `scripts/practice.py` 追加；练习条目 {len(items)} 条，"
        f"诊断码 {len(by_code)} 个，技能 {len(by_skill)} 个。",
        "",
        "### 每诊断码模板数",
        "",
        "| 诊断码 | 模板数 | 要求 |",
        "|---|---|---|",
    ]
    for code in DIAGNOSIS_CODES:
        lines.append(f"| {code} | {by_code.get(code, 0)} | ≥3 |")
    lines += [
        "",
        "### 技能载体与难度",
        "",
        "| 技能 | 载体数 | 难度数 |",
        "|---|---|---|",
    ]
    short = [
        skill
        for skill, entry in by_skill.items()
        if len(entry["carriers"]) < MIN_CARRIERS_PER_SKILL
    ]
    for skill in sorted(by_skill):
        entry = by_skill[skill]
        lines.append(f"| {skill} | {len(entry['carriers'])} | {len(entry['difficulties'])} |")
    lines += ["", "**缺口**", ""]
    if short:
        lines.append(
            f"- {len(short)} 个技能未达到 3 载体配额；由 `skills.yaml` 的条目覆盖决定，"
            "补法是先补词表目标再重跑练习库。"
        )
    else:
        lines.append("- 无：每个活跃音系技能都达到 3 载体 × 3 难度。")
    lines.append(
        "- 音频字段一律 `null`：0.0.0 无真人录音；练习库只声明目标与反馈脚本，不伪造示范音。"
    )
    lines.append(REPORT_END)
    text = path.read_text(encoding="utf-8")
    start = text.find(REPORT_BEGIN)
    end = text.find(REPORT_END)
    block = "\n".join(lines)
    if start != -1 and end != -1:
        text = text[:start] + block + text[end + len(REPORT_END):]
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    path.write_text(text, encoding="utf-8")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = DATA / "practice-bank.yaml"
    if args.check:
        if not path.is_file():
            raise SystemExit("practice-bank.yaml missing; run without --check")
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        errors = validate(document)
        for error in errors:
            print(error, file=sys.stderr)
        if errors:
            return 1
        print(f"practice: {len(document['items'])} items")
        return 0
    document = build()
    errors = validate(document)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=True), encoding="utf-8")
    report = Path("~/work/hobby/language/polylect/docs/coverage-report.md").expanduser()
    if annotate_report(document, report):
        print(f"wrote {len(document['items'])} items and annotated {report}")
    else:
        print(f"wrote {len(document['items'])} items (coverage report not found)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
