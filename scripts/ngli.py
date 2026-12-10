"""Parse the NGLI Rime dictionary for the Shanghai pack.

The dictionary has a YAML metadata header followed by a line-oriented
body of ``hanzi<TAB>spelling[<TAB>weight]`` entries. Three quirks matter:

* ``#`` comment lines appear in the body (802 of them).
* Rows without a spelling are placeholders; they must be skipped.
* Weights are rare (371 rows) and use two incompatible units, so they
  are kept as raw strings and never converted.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

HEADER_END = "..."


@dataclass(frozen=True)
class Entry:
    """One dictionary row with a reading."""

    hanzi: str
    spelling: str
    weight: str | None
    line: int

    @property
    def is_single(self) -> bool:
        return len(self.hanzi) == 1


@dataclass(frozen=True)
class Dictionary:
    """Parsed dictionary rows plus a few derived views."""

    entries: tuple[Entry, ...]

    @property
    def singles(self) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries if entry.is_single)

    @property
    def compounds(self) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries if not entry.is_single)

    def by_hanzi(self) -> dict[str, tuple[Entry, ...]]:
        grouped: dict[str, list[Entry]] = {}
        for entry in self.entries:
            grouped.setdefault(entry.hanzi, []).append(entry)
        return {hanzi: tuple(rows) for hanzi, rows in grouped.items()}


def parse_text(text: str) -> Dictionary:
    """Parse dictionary text; comment and header handling is deterministic."""
    entries: list[Entry] = []
    in_body = False
    for number, raw in enumerate(text.splitlines(), start=1):
        if not in_body:
            if raw.strip() == HEADER_END:
                in_body = True
            continue
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        hanzi, sep, rest = raw.partition("\t")
        if not sep:
            continue
        fields = rest.split("\t")
        spelling = fields[0].strip()
        if not spelling:
            continue
        weight = None
        if len(fields) > 1 and fields[1].strip():
            weight = fields[1].strip()
        entries.append(Entry(hanzi=hanzi, spelling=spelling, weight=weight, line=number))
    return Dictionary(tuple(entries))


def parse_file(path: Path) -> Dictionary:
    """Parse a dictionary file from disk."""
    return parse_text(path.read_text(encoding="utf-8"))
