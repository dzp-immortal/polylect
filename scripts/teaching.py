#!/usr/bin/env python3
"""Generate the teaching scripts for the Shanghai pack.

Every diagnosis code gets two misconceptions across three carriers plus one
positive script, generated from the code list and the written content in this
module. Nothing is hand-written per item, which is the rule in
``docs/24-learning-loop.md`` LC4.2 / LC5.2.

Usage::

    python3 scripts/teaching.py
    python3 scripts/teaching.py --check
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
# Two common misconceptions per diagnosis code (LC5.2), written as the
# learner's belief, not as jargon.
MISCONCEPTIONS: dict[str, tuple[str, str]] = {
    "ToneContourWrong": (
        "把降调读成平调，觉得「差不多」",
        "每个字都从同一个高音起，句子里没有高低起伏",
    ),
    "ToneRegisterWrong": (
        "整句比示范高一大截，以为大声就是读对",
        "压得很低，怕吵到别人",
    ),
    "ToneTimingWrong": (
        "每个字都拖一样长，听不出前后谁长谁短",
        "最后一个字总是拖尾，收不住",
    ),
    "EnteringMissing": (
        "把入声读成一个短一点的舒声，结尾没有突然关住",
        "结尾加了 -h 的气息，但喉塞没关上",
    ),
    "DurationWrong": (
        "入声拖得和舒声一样长",
        "怕听不清，把短字读成两拍",
    ),
    "VoicingWrong": (
        "清音发成浊音，b/p 不分",
        "浊音发成清音，气声不够",
    ),
    "NotEvaluable": (
        "在嘈杂环境里录，以为 App 能听清",
        "麦克风贴太近，爆音了还继续",
    ),
}
# What the learner can check by themselves, per code (LC5.3: action first).
CHECKS: dict[str, str] = {
    "ToneContourWrong": "最后一个字是否比第一个字低",
    "ToneRegisterWrong": "同一句里最高和最低相差是否超过 3 个音级",
    "ToneTimingWrong": "前后两个字的长度是否明显不同",
    "EnteringMissing": "结尾是否有突然关断，而不是慢慢变轻",
    "DurationWrong": "入声字是否只占舒声的一半左右",
    "VoicingWrong": "手放喉咙上，浊音是否在出声前有振动",
    "NotEvaluable": "环境噪声是否低于说话声，录音是否没有爆音",
}
NEXT: dict[str, str] = {
    "ToneContourWrong": "先听一个正确调型，再只改结尾",
    "ToneRegisterWrong": "用同一句低一档再读一次，保持高低差",
    "ToneTimingWrong": "拍手打节奏，再按节奏读",
    "EnteringMissing": "先做入声感知，再读一个单字入声",
    "DurationWrong": "用入声/舒声对比听辨，再读",
    "VoicingWrong": "清浊最小对立听辨，再读一个词",
    "NotEvaluable": "换到安静处，麦克风离嘴 10–15 厘米重录",
}
# Which carrier each code's scripts use; three carriers per code (LC5.2).
CARRIERS = ("syllable", "word", "frame")
# Two misconceptions per code times three carriers (LC5.2).
MIN_NEGATIVE_SCRIPTS = 6


def load(name: str) -> dict[str, Any]:
    path = DATA / name
    if not path.is_file():
        raise SystemExit(f"missing data file: {path}")
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise SystemExit(f"not a mapping: {path}")
    return document


def positive_script(code: str) -> dict[str, Any]:
    """Every diagnosis code gets one script that confirms a correct try."""
    return {
        "id": f"ts-{code.lower()}-ok",
        "diagnosis": code,
        "skill_kind": "positive",
        "misconception": "",
        "confirm": f"这次{CHECKS[code].rstrip('是否')}对了",
        "explain": "保持这个动作，下一次先用同样的方式起音",
        "cue": "先想一遍刚才做对的动作，再读",
        "model": None,
        "check": CHECKS[code],
        "action": "再读一次，只改这一处",
        "next_exercise": "",
        "positive_variant": None,
        "is_positive": True,
    }


def scripts_for(code: str) -> list[dict[str, Any]]:
    if code not in MISCONCEPTIONS:
        raise SystemExit(f"no misconception text for {code}")
    scripts = []
    for index, misconception in enumerate(MISCONCEPTIONS[code], start=1):
        for carrier in CARRIERS:
            scripts.append(
                {
                    "id": f"ts-{code.lower()}-{carrier}-{index}",
                    "diagnosis": code,
                    "skill_kind": f"{code.lower()}/{carrier}",
                    "misconception": misconception,
                    "confirm": f"这次{CHECKS[code].rstrip('是否')}做到了",
                    "explain": EXPLAIN[code],
                    "cue": CUE[code],
                    "model": None,
                    "check": CHECKS[code],
                    "action": NEXT[code],
                    "next_exercise": "",
                    "positive_variant": f"px-{code.lower()}-{carrier}-{index}-ok",
                    "is_positive": False,
                }
            )
    scripts.append(positive_script(code))
    return scripts


EXPLAIN: dict[str, str] = {
    "ToneContourWrong": "声调不是音量，是音高走向；结尾降下去才算完成",
    "ToneRegisterWrong": "整句听起来比示范高（或低）了一档；高低位置不是音量大小",
    "ToneTimingWrong": "节奏靠字数分配时间，不是每字等长",
    "EnteringMissing": "入声靠结尾突然关住，不是单纯读短",
    "DurationWrong": "入声只占舒声的一半左右，拖长就变成另一个字",
    "VoicingWrong": "清浊靠出声前喉咙振不振动，不靠送气大小",
    "NotEvaluable": "信号不可评时不猜结论，先保证录得清楚",
}
CUE: dict[str, str] = {
    "ToneContourWrong": "像下楼梯一样，最后一级比第一级低",
    "ToneRegisterWrong": "整句像在同一条横线上，不要越读越高",
    "ToneTimingWrong": "像打拍子，短的那个字只占半拍",
    "EnteringMissing": "像说英语 ah 说到一半被掐住喉咙",
    "DurationWrong": "入声像被截断，不要拖尾",
    "VoicingWrong": "手放喉咙上，浊音先振动再出声",
    "NotEvaluable": "先听环境，再开口",
}


def build_teaching() -> dict[str, Any]:
    skills = load("skills.yaml")
    skill_kinds = {skill["id"]: skill["kind"] for skill in skills["skills"]}
    scripts: list[dict[str, Any]] = []
    for code in DIAGNOSIS_CODES:
        for script in scripts_for(code):
            if script["skill_kind"].split("/")[0] in skill_kinds or script["is_positive"]:
                pass
            scripts.append(script)
    # Link next_exercise to the practice bank entries generated by
    # scripts/practice.py; the id scheme is fixed there.
    for script in scripts:
        code = script["diagnosis"].lower()
        carrier = script["skill_kind"].split("/")[-1]
        if script["is_positive"]:
            script["next_exercise"] = f"px-{code}-{CARRIERS[0]}-1"
        else:
            script["next_exercise"] = f"px-{code}-{carrier}-1"
    return {
        "schema_version": 1,
        "generated_by": "scripts/teaching.py",
        "scripts": scripts,
    }


# The practice bank is generated by scripts/practice.py.


def write(document: dict[str, Any], name: str) -> None:
    path = DATA / name
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )


def validate_teaching(document: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    scripts = document.get("scripts", [])
    if not scripts:
        return ["teaching-scripts.yaml has no scripts"]
    by_code: dict[str, list[dict[str, Any]]] = {}
    ids: set[str] = set()
    for script in scripts:
        script_id = str(script.get("id") or "")
        if script_id in ids:
            errors.append(f"duplicate script id: {script_id}")
        ids.add(script_id)
        code = script.get("diagnosis")
        if code not in DIAGNOSIS_CODES:
            errors.append(f"{script_id}: unknown diagnosis {code}")
            continue
        by_code.setdefault(code, []).append(script)
        for field in ("confirm", "explain", "cue", "check", "action"):
            if not str(script.get(field) or "").strip():
                errors.append(f"{script_id}: empty {field}")
        if not script.get("is_positive") and not str(script.get("misconception") or "").strip():
            errors.append(f"{script_id}: empty misconception")
        if not script.get("next_exercise"):
            errors.append(f"{script_id}: no next_exercise")
    for code in DIAGNOSIS_CODES:
        group = by_code.get(code, [])
        negatives = [s for s in group if not s.get("is_positive")]
        positives = [s for s in group if s.get("is_positive")]
        if len(negatives) < MIN_NEGATIVE_SCRIPTS:
            errors.append(
                f"{code}: needs {MIN_NEGATIVE_SCRIPTS} scripts (2 misconceptions x 3 carriers), "
                f"has {len(negatives)}"
            )
        if len(positives) < 1:
            errors.append(f"{code}: needs one positive script")
        carriers = {str(s["skill_kind"]).split("/")[-1] for s in negatives}
        if carriers != set(CARRIERS):
            errors.append(f"{code}: carriers {sorted(carriers)} != {sorted(CARRIERS)}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = DATA / "teaching-scripts.yaml"
    if args.check:
        if not path.is_file():
            raise SystemExit("teaching-scripts.yaml missing; run without --check")
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        errors = validate_teaching(document)
        for error in errors:
            print(error, file=sys.stderr)
        if errors:
            return 1
        print(f"teaching: {len(document['scripts'])} scripts, {len(DIAGNOSIS_CODES)} codes")
        return 0
    document = build_teaching()
    errors = validate_teaching(document)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    write(document, "teaching-scripts.yaml")
    print(f"wrote {len(document['scripts'])} scripts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
