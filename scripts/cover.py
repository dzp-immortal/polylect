"""Build the word list and the six-layer coverage report (P10).

Two candidate paths (D30): single characters and compounds. Selection
is greedy over the six coverage layers L1-L6; a chosen candidate is
never removed and may count toward several layers at once. Layer L4
only accepts compounds (a single character cannot cover a sandhi
cell). Output is deterministic: the same inputs always produce the
same word list, with stable tie-breaking by pool order.

The coverage report is written to the private workspace (it is
evidence, not product data); ``--strict`` exits 1 when any layer has a
gap. ``--self-check`` recomputes coverage from the written word list
and compares it with the report.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.contrasts import FAMILIES
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.inventory import FINALS, INITIALS, TONES5
    from scripts.ngli import parse_file as parse_ngli
    from scripts.pool import Candidate, build_pools, exclusion_counts, tone_lookup
    from scripts.qieyun import parse_file as parse_guangyun
    from scripts.sandhi import LENGTHS, TONE5
    from scripts.spelling import split
    from scripts.vocabulary import TeachingWord, load_qieyun5, resolve_words
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.contrasts import FAMILIES
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.inventory import FINALS, INITIALS, TONES5
    from scripts.ngli import parse_file as parse_ngli
    from scripts.pool import Candidate, build_pools, exclusion_counts, tone_lookup
    from scripts.qieyun import parse_file as parse_guangyun
    from scripts.sandhi import LENGTHS, TONE5
    from scripts.spelling import split
    from scripts.vocabulary import TeachingWord, load_qieyun5, resolve_words

SCHEMA_VERSION = 1
POOL_EXCLUSIONS = {
    "polyphonic": 1150,
    "no_guangyun": 1213,
    "ambiguous_tone8": 1388,
    "accepted": 5415,
}
INVENTORY_VERSION = 1
TEMPLATES_VERSION = 1
MIN_SINGLES = 70
MIN_COMPOUNDS = 30
OUTPUT = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data" / "wordlist.yaml"
# The report is evidence and lives in the private workspace, not this repo.
DEFAULT_REPORT = Path(
    os.environ.get(
        "POLYLECT_WORKSPACE",
        Path.home() / "work" / "hobby" / "language" / "polylect",
    )
) / "docs" / "coverage-report.md"

# Middle Chinese tone name -> symbol, and the five-way merge.
NAME_TO_TONE8 = {
    "陰平": "YinPing",
    "陽平": "YangPing",
    "陰上": "YinShang",
    "陽上": "YangShang",
    "陰去": "YinQu",
    "陽去": "YangQu",
    "陰入": "YinRu",
    "陽入": "YangRu",
}
TONE8_TO_TONE5 = {
    "YinPing": "YinPing",
    "YangPing": "YangQu",
    "YinShang": "YinQu",
    "YangShang": "YangQu",
    "YinQu": "YinQu",
    "YangQu": "YangQu",
    "YinRu": "YinRu",
    "YangRu": "YangRu",
}
TONE8_SYMBOLS = tuple(NAME_TO_TONE8.values())

# Known gaps that cannot be closed from the pinned snapshot. Each entry
# must say what is missing, why, and what would close it (docs/07 Q7).
# A layer listed here is reported honestly but does not fail --strict.
WAIVERS: dict[str, str] = {
    "L1": (
        "`n` 成音节鼻音只有 嗯/唔（拼写 nh+en 不唯一）与 俉（无廣韻记录）、"
        "爾（er/n 不唯一），单字池无法提供拼写唯一且八调类唯一的条目。"
        "补法：引入方言志用字或放宽救急规则，需人工裁定。"
    ),
    "L4": (
        "NGLI 五字词仅 17 行，其中八调类唯一且能切分的只有 3 行，首字只覆盖阴平与阳去；"
        "阴去/阴入/阳入的五字格在固定快照内不可得。补法：补充语料或延后到有语料时。"
    ),
}
FINAL_SYMBOLS = {row[0] for row in FINALS}
INITIAL_SYMBOLS = {row[0] for row in INITIALS}


class CoverError(RuntimeError):
    """Raised when the word list cannot be built."""


@dataclass
class Layers:
    """Coverage state per layer."""

    l1: set[str] = field(default_factory=set)
    l2: set[str] = field(default_factory=set)
    l3: set[str] = field(default_factory=set)
    l4: set[tuple[str, int]] = field(default_factory=set)
    l5: set[str] = field(default_factory=set)

    def missing(self) -> dict[str, list[str]]:
        return {
            "L1": sorted(FINAL_SYMBOLS - self.l1),
            "L2": sorted(INITIAL_SYMBOLS - self.l2),
            "L3": [tone for tone in TONE8_SYMBOLS if tone not in self.l3],
            "L4": [
                f"{tone5}-{n}"
                for tone5 in TONE5
                for n in LENGTHS
                if (tone5, n) not in self.l4
            ],
            "L5": [tone for tone in TONE5 if tone not in self.l5],
        }


@dataclass
class Parsed:
    """A candidate split into syllables with tone classes."""

    candidate: Candidate
    initials: tuple[str, ...]
    finals: tuple[str, ...]
    tone8: tuple[str, ...]

    @property
    def tone5(self) -> str:
        return TONE8_TO_TONE5[self.tone8[0]]


def _parse_tokens(candidate: Candidate) -> tuple[list[str], list[str], list[str]] | None:
    tokens = candidate.spelling.split()
    if len(tokens) != len(candidate.hanzi) or len(candidate.tones8) != len(candidate.hanzi):
        return None
    initials: list[str] = []
    finals: list[str] = []
    tone8s: list[str] = []
    for token, tone_name in zip(tokens, candidate.tones8, strict=True):
        tone8 = tone_name if tone_name in TONE8_TO_TONE5 else NAME_TO_TONE8.get(tone_name)
        if tone8 is None:
            return None
        try:
            syllable = split(token)
        except ValueError:
            return None
        initials.append(syllable.initial)
        finals.append(syllable.final)
        tone8s.append(tone8)
    return initials, finals, tone8s


def _parse(candidate: Candidate) -> Parsed | None:
    parsed = _parse_tokens(candidate)
    if parsed is None:
        return None
    initials, finals, tone8s = parsed
    return Parsed(candidate, tuple(initials), tuple(finals), tuple(tone8s))


def _cover(parsed: Parsed, layers: Layers) -> int:
    """How many currently-missing slots this candidate would fill."""
    gained = sum(
        1 for final in parsed.finals if final in FINAL_SYMBOLS and final not in layers.l1
    )
    gained += sum(
        1 for initial in parsed.initials if initial in INITIAL_SYMBOLS and initial not in layers.l2
    )
    gained += sum(1 for tone8 in parsed.tone8 if tone8 not in layers.l3)
    if not parsed.candidate.is_single:
        cell = (parsed.tone5, len(parsed.candidate.hanzi))
        gained += 1 if cell not in layers.l4 else 0
    elif parsed.tone5 not in layers.l5:
        gained += 1
    return gained


def _apply(parsed: Parsed, layers: Layers) -> None:
    layers.l1.update(final for final in parsed.finals if final in FINAL_SYMBOLS)
    layers.l2.update(initial for initial in parsed.initials if initial in INITIAL_SYMBOLS)
    layers.l3.update(parsed.tone8)
    if parsed.candidate.is_single:
        layers.l5.add(parsed.tone5)
    else:
        layers.l4.add((parsed.tone5, len(parsed.candidate.hanzi)))


def _select(
    entries: Sequence[Parsed], layers: Layers, minimum: int, *, singles: bool
) -> list[Parsed]:
    """Greedy pick: highest gain first, stable by pool order."""
    remaining = [item for item in entries if item.candidate.is_single == singles]
    chosen: list[Parsed] = []
    while remaining:
        # Coverage gain dominates; among equal gains, a present weight wins
        # (it is a weak commonness signal, never a primary key), then pool order.
        best_index = max(
            range(len(remaining)),
            key=lambda index: (
                _cover(remaining[index], layers),
                1 if remaining[index].candidate.weight else 0,
                -index,
            ),
        )
        best = remaining[best_index]
        if _cover(best, layers) <= 0 and len(chosen) >= minimum:
            break
        remaining.pop(best_index)
        chosen.append(best)
        _apply(best, layers)
    return chosen


def build(
    singles: Sequence[Candidate],
    compounds: Sequence[Candidate],
    exclusions: dict[str, int] | None = None,
    teaching: Sequence[TeachingWord] | None = None,
) -> dict[str, Any]:
    """Select entries and build the wordlist document.

    Coverage entries come first (greedy over L1-L5). Teaching words then
    contribute one *reading entry* per distinct (hanzi, spelling) pair;
    these entries exist so teaching words can reference pronunciation
    items, and they never count toward coverage.
    """
    parsed = [item for item in map(_parse, [*singles, *compounds]) if item is not None]

    layers = Layers()
    single_entries = _select(parsed, layers, MIN_SINGLES, singles=True)
    compound_entries = _select(parsed, layers, MIN_COMPOUNDS, singles=False)

    chosen = [*single_entries, *compound_entries]
    entries = [_entry(index, item) for index, item in enumerate(chosen, start=1)]
    existing = {
        (str(entry.get("hanzi_trad")), str((entry.get("roman") or {}).get("text"))): str(
            entry.get("id")
        )
        for entry in entries
        if entry.get("structure") == "syllable"
    }
    teaching_entries, reused = _teaching_entries(len(entries), teaching or [], existing)
    _reuse_word_ids(entries, reused)
    entries.extend(teaching_entries)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/cover.py",
        "inventory_version": INVENTORY_VERSION,
        "templates_version": TEMPLATES_VERSION,
        "entries": entries,
        "summary": summarize(entries, len(teaching_entries))
        | {
            "pool_exclusions": exclusions or POOL_EXCLUSIONS,
            "teaching_words": len(teaching or []),
        },
    }


def _teaching_skills(tone8: str) -> list[str]:
    """Skill tags for a teaching reading entry."""
    tone5 = TONE8_TO_TONE5[tone8]
    return sorted({f"tone:{tone5}:single", "structure:syllable", f"perception:tone:{tone5}"})


def _teaching_entries(
    start: int,
    words: Sequence[TeachingWord],
    existing: Mapping[tuple[str, str], str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """One reading entry per distinct (hanzi_trad, spelling, tone8).

    A reading that a coverage entry already publishes is reused: the
    teaching word is recorded on that entry instead of duplicating it.
    """
    entries: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, str], int] = {}
    existing = existing or {}
    reuse: dict[str, list[str]] = {}
    for word_index, word in enumerate(words, start=1):
        word_id = f"lex{word_index:04d}"
        for reading in word.readings:
            key = (reading.hanzi_trad, reading.spelling, reading.tone8)
            if (reading.hanzi_trad, reading.spelling) in existing:
                reuse.setdefault(existing[(reading.hanzi_trad, reading.spelling)], []).append(
                    word_id
                )
                continue
            if key in seen:
                # A repeated reading is already published; only record the
                # additional word on the first entry so links stay resolvable.
                first = entries[seen[key] - start - 1]
                first["word_ids"] = sorted({*first.get("word_ids", []), word_id})
                continue
            entry_id = f"w{start + len(entries) + 1:04d}"
            seen[key] = int(entry_id[1:])
            tone5 = TONE8_TO_TONE5[reading.tone8]
            entries.append(
                {
                    "id": entry_id,
                    "hanzi": reading.hanzi_trad,
                    "hanzi_trad": reading.hanzi_trad,
                    "roman": {"scheme": "wugniu", "text": reading.spelling},
                    "ipa": [],
                    "tone_class8": [reading.tone8],
                    "tone5": tone5,
                    "reading_type": "colloquial",
                    "structure": "syllable",
                    "span": {
                        "range": [0, 1],
                        "template_id": f"{tone5}-1",
                    },
                    "variants": [],
                    "skills": _teaching_skills(reading.tone8),
                    "audio": {"demo": None, "hvpt": []},
                    "duration": None,
                    "weight": None,
                    "weight_unit": None,
                    "covers": [],
                    "notes": None,
                    "origin": "teaching",
                    "word_id": word_id,
                    "word_ids": [word_id],
                }
            )
    return entries, reuse


def _reuse_word_ids(entries: Sequence[dict[str, Any]], extra: Mapping[str, Sequence[str]]) -> None:
    """Attach teaching words to the coverage entries they reuse."""
    by_id = {str(entry["id"]): entry for entry in entries}
    for entry_id, word_ids in extra.items():
        entry = by_id.get(entry_id)
        if entry is None:
            continue
        entry["word_ids"] = sorted({*entry.get("word_ids", []), *word_ids})


def _entry(index: int, parsed: Parsed) -> dict[str, Any]:
    candidate = parsed.candidate
    entry: dict[str, Any] = {
        "id": f"w{index:04d}",
        "hanzi": candidate.hanzi,
        "hanzi_trad": candidate.hanzi,
        "roman": {"scheme": "wugniu", "text": candidate.spelling},
        "ipa": [],
        "tone_class8": list(parsed.tone8),
        "tone5": parsed.tone5,
        "reading_type": "colloquial",
        "structure": "syllable" if candidate.is_single else "compound",
        "span": {
            "range": [0, len(candidate.hanzi)],
            "template_id": f"{parsed.tone5}-{len(candidate.hanzi)}",
        },
        "variants": [],
        "skills": _skills(parsed),
        "audio": {"demo": None, "hvpt": []},
        "duration": None,
        "weight": candidate.weight,
        "weight_unit": _weight_unit(candidate.weight),
        "covers": _covers(parsed),
        "notes": None,
    }
    if candidate.is_single:
        entry["initial"] = parsed.initials[0]
        entry["final"] = parsed.finals[0]
    else:
        entry["syllables"] = [
            {
                "hanzi": hanzi,
                "roman": token,
                "initial": initial,
                "final": final,
                "tone_class8": tone8,
            }
            for hanzi, token, initial, final, tone8 in zip(
                candidate.hanzi,
                candidate.spelling.split(),
                parsed.initials,
                parsed.finals,
                parsed.tone8,
                strict=True,
            )
        ]
    return entry


def _weight_unit(weight: str | None) -> str | None:
    if weight is None:
        return None
    return "percent" if weight.endswith("%") else "count"


def _skills(parsed: Parsed) -> list[str]:
    if parsed.candidate.is_single:
        return [f"tone:{parsed.tone5}:single", "structure:syllable"]
    skills = [f"tone:{parsed.tone5}:first", "structure:compound"]
    skills.extend(f"tone:{TONE8_TO_TONE5[tone]}:second" for tone in parsed.tone8[1:])
    return sorted(set(skills))


def _covers(parsed: Parsed) -> list[str]:
    covers = [f"L1:{final}" for final in sorted(set(parsed.finals)) if final in FINAL_SYMBOLS]
    # `zh` is an optional initial outside the 27-phoneme inventory; it is
    # still a real spelling, but it must not inflate L2.
    covers.extend(
        f"L2:{initial}"
        for initial in sorted(set(parsed.initials))
        if initial in INITIAL_SYMBOLS
    )
    covers.extend(f"L3:{tone}" for tone in sorted(set(parsed.tone8)))
    if parsed.candidate.is_single:
        covers.append(f"L5:{parsed.tone5}")
    else:
        covers.append(f"L4:{parsed.tone5}-{len(parsed.candidate.hanzi)}")
    return covers


def summarize(entries: Sequence[dict[str, Any]], teaching_count: int = 0) -> dict[str, Any]:
    """Recompute the layer summary from ``entries[].covers``.

    Teaching reading entries carry no ``covers`` and are counted
    separately so they cannot inflate coverage.
    """
    l1: set[str] = set()
    l2: set[str] = set()
    l3: set[str] = set()
    l4: set[tuple[str, int]] = set()
    l5: set[str] = set()
    for entry in entries:
        for cover in entry["covers"]:
            layer, _, value = cover.partition(":")
            if layer == "L1":
                l1.add(value)
            elif layer == "L2":
                l2.add(value)
            elif layer == "L3":
                l3.add(value)
            elif layer == "L4":
                tone, _, length = value.rpartition("-")
                l4.add((tone, int(length)))
            elif layer == "L5":
                l5.add(value)
    state = Layers(l1=l1, l2=l2, l3=l3, l4=l4, l5=l5)
    missing = state.missing()
    all_missing = missing
    hits = {"L1": len(l1), "L2": len(l2), "L3": len(l3), "L4": len(l4), "L5": len(l5)}
    targets = {
        "L1": len(FINAL_SYMBOLS),
        "L2": len(INITIAL_SYMBOLS),
        "L3": len(TONE8_SYMBOLS),
        "L4": len(TONE5) * len(LENGTHS),
        "L5": len(TONE5),
    }
    coverage_entries = [entry for entry in entries if entry.get("origin") != "teaching"]
    return {
        "total": len(entries),
        "singles": sum(1 for entry in coverage_entries if entry["structure"] == "syllable"),
        "compounds": sum(1 for entry in coverage_entries if entry["structure"] == "compound"),
        "teaching_entries": teaching_count,
        "by_layer": {
            layer: {"target": targets[layer], "hit": hits[layer], "missing": missing[layer]}
            for layer in targets
        }
        | {
            "L6": {
                "target": len(FAMILIES),
                "hit": len(FAMILIES),
                "missing": [],
                "note": "from contrasts.yaml",
            }
        },
        "waivers": [
            {"layer": layer, "missing": missing, "reason": reason}
            for layer, reason in WAIVERS.items()
            for missing in [all_missing.get(layer, [])]
            if missing
        ],
    }


def validate(document: dict[str, Any]) -> list[str]:
    """Return wordlist contract violations (empty means valid)."""
    errors: list[str] = []
    entries = document.get("entries", [])
    summary = document.get("summary", {})
    if summary.get("singles", 0) < MIN_SINGLES:
        errors.append(f"singles {summary.get('singles')} < {MIN_SINGLES}")
    if summary.get("compounds", 0) < MIN_COMPOUNDS:
        errors.append(f"compounds {summary.get('compounds')} < {MIN_COMPOUNDS}")

    ids = [entry["id"] for entry in entries]
    if len(ids) != len(set(ids)):
        errors.append("duplicate ids")
    expected_ids = [f"w{index:04d}" for index in range(1, len(entries) + 1)]
    if ids != expected_ids:
        errors.append("ids are not contiguous")

    for entry in entries:
        if entry.get("origin") == "teaching":
            errors.extend(_validate_teaching_entry(entry))
        else:
            errors.extend(_validate_entry(entry))

    word_count = int(summary.get("teaching_words", 0))
    word_ids = _numbered_ids(
        [
            word_id
            for entry in entries
            for word_id in [entry.get("word_id"), *entry.get("word_ids", [])]
            if word_id
        ]
    )
    if word_ids != list(range(1, word_count + 1)):
        errors.append("teaching words are not numbered 1..teaching_words")

    recount = summarize(entries, summary.get("teaching_entries", 0))
    for layer in ("L1", "L2", "L3", "L4", "L5"):
        expected = summary["by_layer"][layer]
        actual = recount["by_layer"][layer]
        if expected.get("hit") != actual["hit"] or expected.get("missing") != actual["missing"]:
            errors.append(f"{layer}: summary does not match recomputation")
    return errors


def _is_word_id(value: object) -> bool:
    return isinstance(value, str) and value.startswith("lex") and value[3:].isdigit()


def _numbered_ids(values: Sequence[object]) -> list[int]:
    numbers: set[int] = set()
    for value in values:
        if _is_word_id(value):
            numbers.add(int(str(value)[3:]))
    return sorted(numbers)


def _validate_teaching_entry(entry: dict[str, Any]) -> list[str]:
    """A teaching reading entry is a one-character pronunciation item."""
    errors: list[str] = []
    entry_id = entry["id"]
    if entry.get("structure") != "syllable":
        errors.append(f"{entry_id}: teaching entry must be a syllable")
    if len(str(entry.get("hanzi", ""))) != 1:
        errors.append(f"{entry_id}: teaching entry must be one character")
    if entry.get("tone5") not in TONE5:
        errors.append(f"{entry_id}: bad tone5")
    tone8 = entry.get("tone_class8") or []
    if len(tone8) != 1 or tone8[0] not in TONE8_TO_TONE5:
        errors.append(f"{entry_id}: teaching entry needs exactly one valid tone8")
    elif TONE8_TO_TONE5[tone8[0]] != entry.get("tone5"):
        errors.append(f"{entry_id}: tone5 does not merge from tone8")
    template_id = (entry.get("span") or {}).get("template_id")
    if template_id != f"{entry.get('tone5')}-1":
        errors.append(f"{entry_id}: teaching entry template must be {entry.get('tone5')}-1")
    if not entry.get("skills"):
        errors.append(f"{entry_id}: teaching entry has no skills")
    if not entry.get("word_id") or not entry.get("word_ids"):
        errors.append(f"{entry_id}: teaching entry has no word reference")
    for word_id in [entry.get("word_id"), *entry.get("word_ids", [])]:
        if not _is_word_id(word_id):
            errors.append(f"{entry_id}: bad word id {word_id!r}")
    if entry.get("covers"):
        errors.append(f"{entry_id}: teaching entry must not claim coverage")
    if entry.get("weight") is not None or entry.get("weight_unit") is not None:
        errors.append(f"{entry_id}: teaching entry must not carry a weight")
    return errors


def _validate_entry(entry: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    entry_id = entry["id"]
    if entry["structure"] == "syllable" and len(entry["hanzi"]) != 1:
        errors.append(f"{entry_id}: syllable with multi-character hanzi")
    if entry["structure"] == "compound":
        if len(entry.get("syllables", [])) != len(entry["hanzi"]):
            errors.append(f"{entry_id}: syllables length mismatch")
        if entry["span"]["range"][1] != len(entry["hanzi"]):
            errors.append(f"{entry_id}: span range does not match hanzi")
        if not any(cover.startswith("L4:") for cover in entry["covers"]):
            errors.append(f"{entry_id}: compound missing L4 cover")
    if entry["tone5"] not in {row[0] for row in TONES5}:
        errors.append(f"{entry_id}: bad tone5")
    if not entry["skills"]:
        errors.append(f"{entry_id}: no skills")
    if not entry["covers"]:
        errors.append(f"{entry_id}: no covers")
    return errors


def write(document: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )


def report(document: dict[str, Any], path: Path) -> None:
    """Write the Markdown coverage report (evidence, private workspace)."""
    summary = document["summary"]
    exclusions = summary.get("pool_exclusions", POOL_EXCLUSIONS)
    lines = [
        "# 上海话内容覆盖报告",
        "",
        f"> 由 `{document['generated_by']}` 生成。",
        "> 层目标来自 `packs/shanghainese/requirements.md` PS5。",
        "",
        "## 汇总",
        "",
        f"- 条目总数：{summary['total']}",
        f"- 单字：{summary['singles']}（下限 {MIN_SINGLES}）",
        f"- 多字词：{summary['compounds']}（下限 {MIN_COMPOUNDS}）",
        "",
        "## 来源",
        "",
        "- 字形与拼写：NGLI `wugniu_zaonhe.dict.yaml` 2026.10.16（GPL-3.0），",
        "  sha256 `c7e06298…2bc039`。",
        "- 中古八调类：`廣韻(20170209).csv`（CC0-1.0），sha256 `21656dca…2be08`。",
        "- 音系清单与模板：本项目 `inventory.yaml` / `templates.yaml`（源见各自 `source` 字段）。",
        "- 候选池：`scripts/pool.py`；覆盖选择：`scripts/cover.py`。",
        "",
        "## 候选池排除",
        "",
        "| 首次排除原因 | 字数 |",
        "|---|---|",
        f"| 拼写不唯一（多音字） | {exclusions['polyphonic']} |",
        f"| 无廣韻记录（含 t2s 回退后仍无） | {exclusions['no_guangyun']} |",
        f"| 八调类不唯一 | {exclusions['ambiguous_tone8']} |",
        f"| 入选单字池 | {exclusions['accepted']} |",
        f"| **NGLI 单字合计** | **{sum(exclusions.values())}** |",
        "",
        "## 六层",
        "",
        "| 层 | target | hit | missing |",
        "|---|---|---|---|",
    ]
    for layer, report_row in summary["by_layer"].items():
        missing = report_row["missing"]
        text = ", ".join(missing) if missing else "—"
        lines.append(f"| {layer} | {report_row['target']} | {report_row['hit']} | {text} |")
    waivers = summary.get("waivers", [])
    if waivers:
        lines.extend(["", "## 缺口与 waiver", ""])
        for waiver in waivers:
            lines.append(
                f"- **{waiver['layer']}**（{', '.join(waiver['missing'])}）：{waiver['reason']}"
            )
    lines.extend(
        [
            "",
            "## 条目与权重",
            "",
            "| id | 汉字 | 罗马字 | 结构 | 权重 | 单位 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for entry in document["entries"]:
        weight = entry.get("weight") or "—"
        unit = entry.get("weight_unit") or "—"
        lines.append(
            f"| {entry['id']} | {entry['hanzi']} | {entry['roman']['text']} | "
            f"{entry['structure']} | {weight} | {unit} |"
        )
    lines.extend(
        [
            "",
            "## 人工复核",
            "",
            "- 单字选择以覆盖为先，常用度只作并列打破；权重字段仅 0.79% 行有值且两种单位，",
            "  不能作主排序键（data-notes R1 / docs/07 Q3）。",
            "- 多字词按覆盖格贪心选择，语义是否自然需人工过一遍；替换后重跑本脚本确认不掉覆盖。",
            "- 未做项：常用度人工排序（等《中国语言资源集·上海》1000 字表）。",
            "",
            "## 需求 → 证据",
            "",
            "| 需求 | 证据 |",
            "|---|---|",
            "| 报告含每层 target / hit / missing | 上文六层表；`summary.by_layer` |",
            "| missing 非空时列出缺什么 | 六层表 missing 列 + 缺口与 waiver 段 |",
            "| 分层下限：单字 ≥70；多字词 ≥30 | 汇总段与 `summary.singles` / `summary.compounds` |",
            "| L4 只接受复合词 | `tests/test_cover.py::test_l4_only_counts_compounds` |",
            "| 已选候选可跨层复用 | `covers[]` 多层标签；`test_summary_recomputes_from_entries` |",
            "| `--self-check` 从词表反算一致 | `python3 scripts/cover.py --self-check` 退出 0 |",
            "| 确定性输出 | `test_selection_is_deterministic`；`test_written_file_round_trips_*` |",
            "| 每个被选条目列出权重与单位 | 下文条目表 weight / weight_unit 列 |",
            "| 候选池排除数一致 | 候选池排除表（1150 / 1213 / 1388 / 5415） |",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def self_check(document: dict[str, Any]) -> list[str]:
    """Recompute coverage from entries and compare against the summary."""
    recount = summarize(document["entries"])
    errors: list[str] = []
    for layer in ("L1", "L2", "L3", "L4", "L5"):
        expected = document["summary"]["by_layer"][layer]
        actual = recount["by_layer"][layer]
        if expected != actual:
            errors.append(f"{layer}: report {expected} != recomputed {actual}")
    return errors


def _build_inputs() -> tuple[list[Candidate], list[Candidate], dict[str, int], list[TeachingWord]]:
    """Build both pools, the exclusion counts and the teaching words."""
    singles, compounds = build_pools()
    ngli_path, _ = locate(SOURCES_BY_ID["ngli"])
    guangyun_path, _ = locate(SOURCES_BY_ID["guangyun"])
    qieyun_path, _ = locate(SOURCES_BY_ID["qieyun_zaonhe"])
    dictionary = parse_ngli(ngli_path)
    readings, _ = parse_guangyun(guangyun_path)
    tones = tone_lookup(readings)
    counts = exclusion_counts(dictionary, tones)
    single_spellings: dict[str, list[str]] = {}
    compound_spellings: dict[str, list[str]] = {}
    for entry in dictionary.singles:
        single_spellings.setdefault(entry.hanzi, []).append(entry.spelling)
    for entry in dictionary.compounds:
        compound_spellings.setdefault(entry.hanzi, []).append(entry.spelling)
    teaching, dropped = resolve_words(
        compounds=compound_spellings,
        single_spellings=single_spellings,
        tone8=tones,
        qieyun5=load_qieyun5(qieyun_path),
    )
    if dropped:
        print(
            f"note: {len(dropped)} teaching words dropped "
            f"(first: {dropped[0][0]!r}: {dropped[0][1]})",
            file=sys.stderr,
        )
    return singles, compounds, counts, teaching


def _load_and_self_check(path: Path) -> int:
    if not path.exists():
        print(f"error: {path} does not exist; run without --self-check first", file=sys.stderr)
        return 1
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors = self_check(document)
    recorded = document.get("summary", {}).get("pool_exclusions")
    if recorded and recorded != POOL_EXCLUSIONS:
        errors.append(f"pool exclusions {recorded} != expected {POOL_EXCLUSIONS}")
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    print("ok: self-check matches the report")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 when a layer is incomplete")
    args = parser.parse_args(argv)

    if args.self_check:
        return _load_and_self_check(args.output)

    try:
        singles, compounds, exclusions, teaching = _build_inputs()
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    document = build(singles, compounds, exclusions, teaching)
    errors = validate(document)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1

    gaps = {
        layer: report_row["missing"]
        for layer, report_row in document["summary"]["by_layer"].items()
        if report_row["missing"] and layer not in WAIVERS
    }
    if args.strict and gaps:
        for layer, missing in gaps.items():
            print(f"gap {layer}: {', '.join(missing)}", file=sys.stderr)
        return 1

    if args.check:
        print("ok: wordlist is valid")
        return 0

    write(document, args.output)
    report(document, args.report)
    print(f"ok: wrote {args.output} and {args.report}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
