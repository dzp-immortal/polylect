"""Parse the Guangyun CSV into Middle Chinese tone classes (P03).

Tone class is derived from the initial's voicing plus the classical
tone: fully/partly voiceless initials are yin, fully/partly voiced are
yang. The five-way modern merge is data-driven, not a guess:

* 上声 yin merges into 阴去; 平/上 yang merge into 阳去.
* 平、去、入 keep their register; only the 上 tone disappears.

The Chinese tone names in the source are kept as the canonical keys.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

# 中古八调类. Register first, classical tone second.
TONE8: tuple[str, ...] = (
    "陰平",
    "陽平",
    "陰上",
    "陽上",
    "陰去",
    "陽去",
    "陰入",
    "陽入",
)

# 全清 / 次清 → 阴; 全浊 / 次浊 → 阳.
VOICELESS_INITIALS: frozenset[str] = frozenset(
    {
        # 全清
        "幫", "端", "知", "精", "莊", "章", "見", "影",
        "滂", "透", "徹", "清", "初", "昌", "溪",
        "心", "生", "書", "曉",
        # 次清 already mixed above
    }
)
VOICED_INITIALS: frozenset[str] = frozenset(
    {
        # 全浊
        "並", "定", "澄", "從", "崇", "船", "群", "常",
        "匣", "邪",
        # 次浊
        "明", "泥", "娘", "來", "日", "疑", "云", "以", "俟",
    }
)

CLASSICAL_TONES: dict[str, str] = {"平": "平", "上": "上", "去": "去", "入": "入"}

# 中派归并：上声阴阳分别并入阴去、阳去；其余保持。
TO_TONE5: dict[str, str] = {
    "陰平": "陰平",
    "陽平": "陽去",
    "陰上": "陰去",
    "陽上": "陽去",
    "陰去": "陰去",
    "陽去": "陽去",
    "陰入": "陰入",
    "陽入": "陽入",
}

TONE5: tuple[str, ...] = ("陰平", "陰去", "陽去", "陰入", "陽入")


class GuangyunError(ValueError):
    """Raised when a row cannot be classified."""


@dataclass(frozen=True)
class Reading:
    """One row of the CSV, reduced to what tone derivation needs."""

    hanzi: str
    initial: str
    classical_tone: str
    tone8: str


def classify(initial: str, classical_tone: str) -> str:
    """Return the eight-tone class for an initial + classical tone."""
    tone = CLASSICAL_TONES.get(classical_tone)
    if tone is None:
        raise GuangyunError(f"unknown classical tone: {classical_tone!r}")
    if initial in VOICELESS_INITIALS:
        register = "陰"
    elif initial in VOICED_INITIALS:
        register = "陽"
    else:
        raise GuangyunError(f"unknown initial: {initial!r}")
    return f"{register}{tone}"


def to_tone5(tone8: str) -> str:
    """Merge an eight-tone class into the five modern surface classes."""
    try:
        return TO_TONE5[tone8]
    except KeyError as error:
        raise GuangyunError(f"unknown eight-tone class: {tone8!r}") from error


def parse_rows(rows: Iterable[dict[str, str]]) -> tuple[tuple[Reading, ...], int]:
    """Parse CSV rows; returns readings plus a count of unclassified rows."""
    readings: list[Reading] = []
    skipped = 0
    for row in rows:
        hanzi = (row.get("廣韻字頭(覈校後)") or "").strip()
        initial = (row.get("聲紐") or "").strip()
        tone = (row.get("聲調") or "").strip()
        if not hanzi or not initial or not tone:
            skipped += 1
            continue
        try:
            tone8 = classify(initial, tone)
        except GuangyunError:
            skipped += 1
            continue
        readings.append(Reading(hanzi, initial, tone, tone8))
    return tuple(readings), skipped


def parse_file(path: Path) -> tuple[tuple[Reading, ...], int]:
    """Parse a Guangyun CSV file."""
    with path.open(encoding="utf-8", newline="") as handle:
        return parse_rows(csv.DictReader(handle))


def tone8_by_hanzi(readings: Iterable[Reading]) -> dict[str, frozenset[str]]:
    """Group readings into the set of tone classes each character has."""
    grouped: dict[str, set[str]] = {}
    for reading in readings:
        grouped.setdefault(reading.hanzi, set()).add(reading.tone8)
    return {hanzi: frozenset(tones) for hanzi, tones in grouped.items()}
