"""Build candidate pools for content selection (P08).

Two pools share the same tone source: Middle Chinese eight-tone
classes derived from Guangyun with a t2s fallback when the character's
traditional form has no direct record. A character may enter a pool
only if its spelling and its eight-tone class are both unambiguous.

* Single pool: one-character candidates (spelling-unique + tone8-unique).
* Compound pool: 2-5 character words where every character has a
  unique tone8 and the spelling splits into exactly one syllable per
  character. Compounds may legitimately repeat a character.

Sorting is deterministic: ``(len(hanzi), order_in_ngli, weight_key)``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from scripts.dataset import SOURCES_BY_ID, locate
from scripts.ngli import Dictionary, Entry
from scripts.ngli import parse_file as parse_ngli
from scripts.qieyun import Reading, tone8_by_hanzi
from scripts.qieyun import parse_file as parse_guangyun

try:
    from opencc import OpenCC
except ImportError:  # pragma: no cover - documented env ships opencc
    OpenCC = None  # type: ignore[assignment,misc]


class PoolError(RuntimeError):
    """Raised when the pools cannot be built from the input data."""


@dataclass(frozen=True)
class Candidate:
    """One candidate character or word."""

    hanzi: str
    spelling: str
    weight: str | None
    order: int
    tones8: tuple[str, ...]

    @property
    def is_single(self) -> bool:
        return len(self.hanzi) == 1

    def sort_key(self) -> tuple[int, int, tuple[str, ...]]:
        """Stable ordering; missing weights sort last, deterministically."""
        return (len(self.hanzi), self.order, _weight_key(self.weight))


def _weight_key(weight: str | None) -> tuple[str, ...]:
    """Present weights sort before missing ones, without comparing units."""
    return ("1", "") if weight is None else ("0", weight)


def tone_lookup(readings: Iterable[Reading]) -> Callable[[str], frozenset[str]]:
    """Return a function mapping hanzi to tone classes with t2s fallback.

    Uses simplified-character fallback only when the traditional form
    has no direct Guangyun record. Requires ``opencc`` at call time;
    callers that want a hard dependency-free build should pass only
    direct matches (see :func:`build_pools`).
    """
    direct = tone8_by_hanzi(readings)
    if OpenCC is None:  # pragma: no cover
        return lambda hanzi: direct.get(hanzi, frozenset())

    converter = OpenCC("t2s")
    simplified: dict[str, set[str]] = {}
    for hanzi, tones in direct.items():
        simplified.setdefault(converter.convert(hanzi), set()).update(tones)

    def lookup(hanzi: str) -> frozenset[str]:
        # Direct traditional record wins; fall back to the t2s equivalent.
        own = direct.get(hanzi)
        if own:
            return own
        return frozenset(simplified.get(converter.convert(hanzi), ()))

    return lookup


def _ngli_order(dictionary: Dictionary) -> dict[str, int]:
    order: dict[str, int] = {}
    for entry in dictionary.entries:
        order.setdefault(entry.hanzi, entry.line)
    return order


def build_single_pool(
    dictionary: Dictionary,
    tones: Callable[[str], frozenset[str]],
) -> list[Candidate]:
    """One-character candidates: spelling-unique and tone8-unique."""
    grouped: dict[str, list[Entry]] = {}
    for entry in dictionary.singles:
        grouped.setdefault(entry.hanzi, []).append(entry)

    order = _ngli_order(dictionary)
    pool: list[Candidate] = []
    for hanzi, rows in grouped.items():
        spellings = {row.spelling for row in rows}
        if len(spellings) != 1:
            continue
        tone8 = tones(hanzi)
        if len(tone8) != 1:
            continue
        pool.append(
            Candidate(
                hanzi=hanzi,
                spelling=spellings.pop(),
                weight=rows[0].weight,
                order=order[hanzi],
                tones8=tuple(sorted(tone8)),
            )
        )
    pool.sort(key=Candidate.sort_key)
    return pool


def build_compound_pool(
    dictionary: Dictionary,
    tones: Callable[[str], frozenset[str]],
    *,
    min_length: int = 2,
    max_length: int = 5,
) -> list[Candidate]:
    """Compounds whose characters each have exactly one tone class.

    A compound row carries its own spelling, so a character that is
    polyphonic in isolation is not ambiguous here: the row fixes the
    reading. The tone-class uniqueness is what makes the cell
    deterministic.
    """
    order = _ngli_order(dictionary)
    seen: set[str] = set()
    pool: list[Candidate] = []
    for entry in dictionary.compounds:
        if not min_length <= len(entry.hanzi) <= max_length:
            continue
        tokens = entry.spelling.split()
        if len(tokens) != len(entry.hanzi):
            continue
        classes: list[str] = []
        ok = True
        for char in entry.hanzi:
            tone8 = tones(char)
            if len(tone8) != 1:
                ok = False
                break
            classes.append(next(iter(tone8)))
        if not ok or entry.hanzi in seen:
            continue
        seen.add(entry.hanzi)
        pool.append(
            Candidate(
                hanzi=entry.hanzi,
                spelling=entry.spelling,
                weight=entry.weight,
                order=order.get(entry.hanzi, entry.line),
                tones8=tuple(classes),
            )
        )
    pool.sort(key=Candidate.sort_key)
    return pool


def build_pools(
    reference: Path | None = None,
    cache: Path | None = None,
) -> tuple[list[Candidate], list[Candidate]]:
    """Build both pools from the pinned snapshot."""
    ngli_path, _ = locate(SOURCES_BY_ID["ngli"], reference=reference, cache=cache)
    guangyun_path, _ = locate(SOURCES_BY_ID["guangyun"], reference=reference, cache=cache)
    dictionary = parse_ngli(ngli_path)
    readings, _ = parse_guangyun(guangyun_path)
    tones = tone_lookup(readings)
    return build_single_pool(dictionary, tones), build_compound_pool(dictionary, tones)


def exclusion_counts(
    dictionary: Dictionary, tones: Callable[[str], frozenset[str]]
) -> dict[str, int]:
    """Why characters were dropped, first reason wins (data-notes R4).

    Order matches the requirement: polyphonic spelling, then no Guangyun
    record, then more than one tone class.
    """
    grouped: dict[str, list[Entry]] = {}
    for entry in dictionary.singles:
        grouped.setdefault(entry.hanzi, []).append(entry)
    counts = {"polyphonic": 0, "no_guangyun": 0, "ambiguous_tone8": 0, "accepted": 0}
    for hanzi, rows in grouped.items():
        if len({row.spelling for row in rows}) > 1:
            counts["polyphonic"] += 1
            continue
        tone8 = tones(hanzi)
        if not tone8:
            counts["no_guangyun"] += 1
        elif len(tone8) > 1:
            counts["ambiguous_tone8"] += 1
        else:
            counts["accepted"] += 1
    return counts


def summary(singles: list[Candidate], compounds: list[Candidate]) -> dict[str, object]:
    """Counts for the coverage report and evidence."""
    by_length: dict[int, int] = {}
    for candidate in compounds:
        by_length[len(candidate.hanzi)] = by_length.get(len(candidate.hanzi), 0) + 1
    by_tone8: dict[str, int] = {}
    for candidate in singles:
        for tone in candidate.tones8:
            by_tone8[tone] = by_tone8.get(tone, 0) + 1
    return {
        "singles": len(singles),
        "compounds": len(compounds),
        "compound_by_length": dict(sorted(by_length.items())),
        "singles_by_tone8": dict(sorted(by_tone8.items())),
    }
