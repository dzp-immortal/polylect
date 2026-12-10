"""Word-frequency source and selection quotas (P17).

The frequency source is not settled, so this script does two honest
things instead of inventing ranks:

* It writes ``data/frequency-source.md`` naming the candidate sources,
  their licences, and the exact quota rules the teaching lexicon must
  meet once source data exists.
* It verifies that every entry claiming a ``frequency_rank`` also names
  a ``frequency_source`` (HC-21), and that the two lexicons are kept
  separate (D49/D58).

Nothing here fabricates a rank. The NGLI weight column is explicitly
rejected as a primary frequency source (0.79% coverage, two units).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
REPO = Path(__file__).resolve().parents[1]
OUTPUT = REPO / "packs" / "shanghainese" / "data" / "frequency-source.md"
WORDLIST = REPO / "packs" / "shanghainese" / "data" / "wordlist.yaml"
LEXICON = REPO / "packs" / "shanghainese" / "data" / "lexicon.yaml"
DIAGNOSTIC = REPO / "packs" / "shanghainese" / "data" / "diagnostic-set.yaml"

# Quotas from PS7 (requirements.md): high-frequency >=50%, scenarios >=30%,
# phonological coverage >=20%. They must sum to 100.
QUOTAS = {"high_frequency": 50, "scenario": 30, "phonological": 20}
QUOTA_TOTAL = 100
HF_MIN = 50
SCENARIO_MIN = 30
PHON_MIN = 20
LEXICON_MIN = 200
LEXICON_MAX = 300
SINGLE_SYLLABLE_MAX_PERCENT = 40
NGLI_WEIGHT_COVERAGE = "371 / 46,860 rows (0.79%); 247 percent, 124 raw count"


@dataclass(frozen=True)
class SourceOption:
    """A candidate word-frequency source."""

    id: str
    name: str
    url: str
    licence: str
    status: str
    note: str


SOURCES: tuple[SourceOption, ...] = (
    SourceOption(
        id="ngli-weight",
        name="NGLI dictionary weight column",
        url="https://github.com/NGLI/rime-wugniu_zaonhe",
        licence="GPL-3.0 (dict file header)",
        status="rejected as primary",
        note=NGLI_WEIGHT_COVERAGE + "; two incompatible units, so it can only break ties",
    ),
    SourceOption(
        id="zaonhe-lexicon",
        name="CjangCjengh/chinese-dialect-lexicons zaonhe.txt",
        url="https://github.com/CjangCjengh/chinese-dialect-lexicons",
        licence="unstated",
        status="reference only",
        note="no licence field; usable for cross-checking IPA, not for distributing derived ranks",
    ),
    SourceOption(
        id="shanghai-resource-book",
        name="《中国语言资源集·上海》1000 字表",
        url="ISBN 9787309165975",
        licence="purchased book, personal use",
        status="pending acquisition",
        note="the intended authoritative commonness source; until it is available, ranks stay null",
    ),
)


class FrequencyError(RuntimeError):
    """Raised when a quota or rank invariant is violated."""


def build_document() -> str:
    """Render the Markdown source-and-quota note."""
    lines = [
        "# 上海话词频来源与选词配额",
        "",
        "> 由 `scripts/frequency.py` 生成，`--verify` 校验。",
        "> 规则来源：`packs/shanghainese/requirements.md` PS7、`docs/03-alignment.md` D49、",
        "> `docs/05-constraints.md` HC-21。",
        "",
        "## 结论",
        "",
        "**词频源未定，`frequency_rank` 一律为 `null`。** 不伪造 rank，不拿 NGLI 权重当主词频。",
        "",
        "## 候选来源",
        "",
        "| id | 来源 | 许可 | 状态 | 说明 |",
        "|---|---|---|---|---|",
    ]
    for source in SOURCES:
        lines.append(
            f"| `{source.id}` | {source.name} | {source.licence} "
            f"| {source.status} | {source.note} |"
        )
    lines.extend(
        [
            "",
            "## 教学核心词表配额",
            "",
            "| 目标 | 配额 | 说明 |",
            "|---|---|---|",
            f"| 高频词 | ≥{QUOTAS['high_frequency']}% | 需要词频源；源未定时按可学性与场景覆盖选 |",
            f"| 场景词 | ≥{QUOTAS['scenario']}% | 6 个场景用词 |",
            f"| 音系覆盖词 | ≥{QUOTAS['phonological']}% | 只保留发音覆盖，不挤压常用词 |",
            "",
            f"- 词表规模 {LEXICON_MIN}–{LEXICON_MAX} 词。",
            f"- 单音节词 ≤{SINGLE_SYLLABLE_MAX_PERCENT}%。",
            "- 诊断词表独立满足六层覆盖，不占教学词表配额。",
            "",
            "## `frequency_rank` 规则",
            "",
            "- 词频源确定前：`frequency_rank: null`，不写任何推测值。",
            "- 词频源确定后：`frequency_rank` 非空必须同时有 `frequency_source`（HC-21）。",
            "- rank 相同时用词长、NGLI 出现顺序稳定排序。",
        ]
    )
    return "\n".join(lines) + "\n"


def verify_wordlist(document: dict[str, Any]) -> list[str]:
    """Check the rank/source invariant on the word list."""
    errors: list[str] = []
    for entry in document.get("entries", []):
        rank = entry.get("frequency_rank")
        source = entry.get("frequency_source")
        if rank is not None and not source:
            errors.append(f"{entry.get('id')}: frequency_rank without frequency_source")
        if rank is None and source:
            errors.append(f"{entry.get('id')}: frequency_source without frequency_rank")
    return errors


def verify_quota_arithmetic() -> list[str]:
    """The configured quotas must sum to 100 and respect PS7 bounds."""
    errors: list[str] = []
    total = sum(QUOTAS.values())
    if total != QUOTA_TOTAL:
        errors.append(f"quotas sum to {total}, expected {QUOTA_TOTAL}")
    floors = (
        ("high_frequency", HF_MIN),
        ("scenario", SCENARIO_MIN),
        ("phonological", PHON_MIN),
    )
    for key, floor in floors:
        if QUOTAS[key] < floor:
            errors.append(f"{key} quota must be at least {floor}%")
    return errors


def verify_lexicon(document: dict[str, Any]) -> list[str]:
    """When a lexicon exists, check size, syllable ratio and separation."""
    errors: list[str] = []
    items = document.get("items", [])
    if not items:
        return errors
    if not LEXICON_MIN <= len(items) <= LEXICON_MAX:
        errors.append(f"lexicon has {len(items)} items, expected {LEXICON_MIN}-{LEXICON_MAX}")
    singles = sum(1 for item in items if len(str(item.get("hanzi", ""))) == 1)
    if singles * 100 > len(items) * SINGLE_SYLLABLE_MAX_PERCENT:
        errors.append(
            f"{singles}/{len(items)} single-syllable items exceeds "
            f"{SINGLE_SYLLABLE_MAX_PERCENT}%"
        )
    for item in items:
        if not item.get("items"):
            errors.append(f"{item.get('id')}: no items")
    return errors


def verify_separation(
    lexicon: dict[str, Any] | None, diagnostic: dict[str, Any] | None
) -> list[str]:
    """The teaching lexicon and diagnostic set must be separate files."""
    if lexicon is None or diagnostic is None:
        return []
    teaching_ids = {item.get("id") for item in lexicon.get("items", [])}
    diagnostic_ids = {item.get("id") for item in diagnostic.get("items", [])}
    if not teaching_ids.isdisjoint(diagnostic_ids):
        return ["teaching lexicon and diagnostic set share ids"]
    return []


def _load(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def verify_all() -> list[str]:
    errors = verify_quota_arithmetic()
    wordlist = _load(WORDLIST)
    if wordlist is not None:
        errors.extend(verify_wordlist(wordlist))
    lexicon = _load(LEXICON)
    if lexicon is not None:
        errors.extend(verify_lexicon(lexicon))
    errors.extend(verify_separation(lexicon, _load(DIAGNOSTIC)))
    return errors


def write(path: Path = OUTPUT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_document(), encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)

    errors = verify_all()
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1

    if args.verify:
        print("ok: frequency source and quotas are consistent")
        return 0

    write(args.output)
    print(f"ok: wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
