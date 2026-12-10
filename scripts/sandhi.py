"""Broad-sandhi lookup table for the Shanghai pack (P06).

The table is data, not an algorithm: five surface tone classes times
four lengths gives twenty multi-syllable cells. Every cell is total —
no ``Unsupported``, no ``None``. Yin-qu and yin-ru share one shape, and
yang-ru at length five follows yang-qu (D36).

Curves use five-level double points, e.g. ``[[5,5],[2,1]]`` means
55-21. Interior syllables of a cell repeat the plateau of its shape.
"""

from __future__ import annotations

from dataclasses import dataclass

LEVEL_MIN = 1
LEVEL_MAX = 5


class SandhiError(ValueError):
    """Raised for a tone/length combination outside the table."""


@dataclass(frozen=True)
class Curve:
    """A five-level pitch curve: one (start, end) pair per syllable."""

    points: tuple[tuple[int, int], ...]
    weight: float = 1.0
    provenance: str = "literature:上海市区方言志1988"

    def __post_init__(self) -> None:
        for start, end in self.points:
            if not (LEVEL_MIN <= start <= LEVEL_MAX and LEVEL_MIN <= end <= LEVEL_MAX):
                raise SandhiError(f"levels must be 1-5, got {(start, end)}")

    @property
    def length(self) -> int:
        return len(self.points)

    def as_lists(self) -> list[list[int]]:
        return [[start, end] for start, end in self.points]


@dataclass(frozen=True)
class Cell:
    """One sandhi cell: one or more curves plus unresolved mass."""

    curves: tuple[Curve, ...]
    unresolved: float = 0.0
    unresolved_note: str | None = None


# Shape prototypes: the plateau repeated for interior syllables.
# A 55-21, B 33-44, C 22-44, D 11-23.
_SHAPES: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "A": ((5, 5), (2, 1)),
    "B": ((3, 3), (4, 4)),
    "C": ((2, 2), (4, 4)),
    "D": ((1, 1), (2, 3)),
}


def _curve(shape: str, n: int, *, weight: float = 1.0, provenance: str | None = None) -> Curve:
    """Build a shape curve of length ``n`` by repeating the plateau."""
    head, tail = _SHAPES[shape]
    points = (head,) * (n - 1) + (tail,)
    return Curve(points, weight=weight, provenance=provenance or "literature:上海市区方言志1988")


def _explicit(
    points: tuple[tuple[int, int], ...],
    *,
    weight: float = 1.0,
    provenance: str = "literature:上海市区方言志1988",
) -> Curve:
    return Curve(points, weight=weight, provenance=provenance)


# 阴平: A at every length.
# 阴去/阴入: B, except n=3/4/5 which rise to 55 at the second syllable.
# 阳去: C, same 55 plateau rule.
# 阳入: D for n=2/3; two variants at n=4; yang-qu shape at n=5.
_CELLS: dict[tuple[str, int], Cell] = {
    ("YinPing", 2): Cell((_curve("A", 2),)),
    ("YinPing", 3): Cell((_explicit(((5, 5), (3, 3), (2, 1))),)),
    ("YinPing", 4): Cell((_explicit(((5, 5), (3, 3), (3, 3), (2, 1))),)),
    ("YinPing", 5): Cell((_explicit(((5, 5), (3, 3), (3, 3), (3, 3), (2, 1))),)),
    ("YinQu", 2): Cell((_curve("B", 2),)),
    ("YinQu", 3): Cell((_explicit(((3, 3), (5, 5), (2, 1))),)),
    ("YinQu", 4): Cell((_explicit(((3, 3), (5, 5), (3, 3), (2, 1))),)),
    ("YinQu", 5): Cell((_explicit(((3, 3), (5, 5), (3, 3), (3, 3), (2, 1))),)),
    ("YinRu", 2): Cell((_curve("B", 2),)),
    ("YinRu", 3): Cell((_explicit(((3, 3), (5, 5), (2, 1))),)),
    ("YinRu", 4): Cell((_explicit(((3, 3), (5, 5), (3, 3), (2, 1))),)),
    ("YinRu", 5): Cell((_explicit(((3, 3), (5, 5), (3, 3), (3, 3), (2, 1))),)),
    ("YangQu", 2): Cell((_curve("C", 2),)),
    ("YangQu", 3): Cell((_explicit(((2, 2), (5, 5), (2, 1))),)),
    ("YangQu", 4): Cell((_explicit(((2, 2), (5, 5), (3, 3), (2, 1))),)),
    ("YangQu", 5): Cell((_explicit(((2, 2), (5, 5), (3, 3), (3, 3), (2, 1))),)),
    ("YangRu", 2): Cell((_curve("D", 2),)),
    ("YangRu", 3): Cell((_explicit(((1, 1), (2, 2), (2, 3))),)),
    ("YangRu", 4): Cell(
        (
            _explicit(
                ((1, 1), (2, 2), (2, 2), (2, 3)),
                weight=0.59,
                provenance="literature:高橋2015",
            ),
            _explicit(
                ((2, 2), (5, 5), (3, 3), (2, 1)),
                weight=0.23,
                provenance="literature:高橋2015",
            ),
        ),
        unresolved=0.18,
        unresolved_note="高橋2015 报告 16% 第三变体无曲线，另 2% 未解释残差（D35）",
    ),
    ("YangRu", 5): Cell((_explicit(((2, 2), (5, 5), (3, 3), (3, 3), (2, 1))),)),
}

TONE5: tuple[str, ...] = ("YinPing", "YinQu", "YangQu", "YinRu", "YangRu")
LENGTHS: tuple[int, ...] = (2, 3, 4, 5)


def broad_sandhi(tone5: str, n: int) -> Cell:
    """Return the sandhi cell for a surface tone class and syllable count.

    Total over ``tone5 in TONE5`` and ``n in LENGTHS`` (HC-2). Single
    syllables do not go through this function; look up ``tones5``.
    """
    try:
        return _CELLS[(tone5, n)]
    except KeyError as error:
        raise SandhiError(f"no sandhi cell for {tone5!r} n={n}") from error


def cells() -> dict[tuple[str, int], Cell]:
    """Return a copy of the table, for tests and template generation."""
    return dict(_CELLS)


def tone5_to_shape() -> dict[str, str]:
    """The many-to-one tone5 -> shape mapping (D12)."""
    return {
        "YinPing": "A",
        "YinQu": "B",
        "YinRu": "B",
        "YangQu": "C",
        "YangRu": "D",
    }
