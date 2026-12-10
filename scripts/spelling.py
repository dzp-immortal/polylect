"""Split Wu Chinese romanisation into initials and finals (P04).

Three rules make this non-trivial and are the reason this module
exists instead of a regex in a build script:

* Tight-throat initials are digraphs (``mh nh nk lh kn``) and ``nk``
  is *not* ``n`` + ``k``.
* ``/ɦ/`` has orthographic variants: ``yi``/``y`` (before i), ``yu``
  (before iu), ``wu``/``w`` (before u). They all normalise to ``gh``.
* Tight-throat nasals can stand alone as syllables (姆 mh, 嗯 nh,
  吘 nk); those are syllabic nasals, not initial + empty final.

Unclassified finals raise :class:`UnclassifiedFinal`; callers decide
whether that is a build error (single characters) or a recorded
exception (the documented out-of-table items).
"""

from __future__ import annotations

from dataclasses import dataclass

# Longest first so digraphs win over their first character.
INITIALS: tuple[str, ...] = tuple(
    sorted(
        (
            "ph", "th", "kh", "tsh", "ch",
            "mh", "nh", "nk", "lh", "kn",
            "p", "t", "k", "ts", "c",
            "b", "d", "g", "z", "j",
            "m", "n", "ng", "l", "gn",
            "f", "s", "sh", "h",
            "v", "gh", "zh",
        ),
        key=len,
        reverse=True,
    )
)

# 43 official finals, A12 in packs/shanghainese/linguistics.md.
FINALS: tuple[str, ...] = (
    # 开尾韵 (18)
    "y", "a", "o", "au", "eu", "e", "oe",
    "i", "ia", "iau", "ieu", "ie",
    "u", "ua", "ue", "uoe", "iu", "ioe",
    # 鼻化/鼻尾韵 (12)
    "an", "aon", "en", "on",
    "ian", "iaon", "in", "ion",
    "uan", "uaon", "uen", "iun",
    # 入声韵 (9)
    "aq", "oq", "eq", "iaq", "ioq", "iq", "uaq", "ueq", "iuq",
    # 其他 (4)
    "er", "m", "n", "ng",
)

FINAL_SET: frozenset[str] = frozenset(FINALS)

SYLLABIC_NASAL_BASES: dict[str, str] = {"mh": "m", "nh": "n", "nk": "ng"}

# Tight-throat initials are variants, not phonemes: fold them onto the base.
INITIAL_BASES: dict[str, str] = {"mh": "m", "nh": "n", "nk": "ng", "lh": "l", "kn": "gn"}

SYLLABIC_NASALS: dict[str, str] = {
    "mh": "m",
    "nh": "n",
    "nk": "ng",
    "m": "m",
    "n": "n",
    "ng": "ng",
}

# /ɦ/ before a high vowel is spelled without `gh`. Longest prefix first.
# Value is the final that the bare prefix stands for; a suffix is appended.
ZERO_INITIAL_PREFIXES: tuple[tuple[str, str], ...] = (
    ("yi", "i"),
    ("yu", "iu"),
    ("wu", "u"),
    ("y", "y"),  # alone: [ɿ]; `y` + final: ɦ + that final
    ("w", "u"),
)

DIGRAPH_INITIALS: frozenset[str] = frozenset(
    {
        "ph", "th", "kh", "tsh", "ch",
        "mh", "nh", "nk", "lh", "kn",
        "gh", "zh", "ng", "gn", "sh", "ts",
    }
)


class UnclassifiedFinal(ValueError):
    """Raised when a spelling has an initial but an unknown final."""

    def __init__(self, spelling: str, final: str) -> None:
        super().__init__(f"unclassified final {final!r} in {spelling!r}")
        self.spelling = spelling
        self.final = final


@dataclass(frozen=True)
class Syllable:
    """One split syllable."""

    spelling: str
    initial: str
    final: str
    zero_initial: bool = False
    syllabic_nasal: bool = False


def _zero_initial(spelling: str) -> Syllable | None:
    """Match an orthographic /ɦ/ form; ``None`` means "not one of these"."""
    for prefix, base in ZERO_INITIAL_PREFIXES:
        if not spelling.startswith(prefix):
            continue
        remainder = spelling[len(prefix) :]
        if not remainder:
            return Syllable(spelling, "gh", base, zero_initial=True)
        if prefix == "y" and remainder in FINAL_SET:
            # `y-` precedes i-medial finals: `yaon` is ɦ + `iaon`, not `aon`.
            i_medial = "i" + remainder
            if i_medial in FINAL_SET:
                return Syllable(spelling, "gh", i_medial, zero_initial=True)
            return Syllable(spelling, "gh", remainder, zero_initial=True)
        if prefix in {"yi", "yu", "wu", "w"}:
            final = base + remainder
            if final in FINAL_SET:
                return Syllable(spelling, "gh", final, zero_initial=True)
    return None


def split(spelling: str) -> Syllable:
    """Split one syllable spelling into initial and final.

    ``ng`` and the other nasals are syllables when they stand alone.
    Raises :class:`UnclassifiedFinal` when the remainder is not one of
    the 43 finals (the caller records such rows as exceptions).
    """
    if not spelling or spelling != spelling.strip():
        raise UnclassifiedFinal(spelling, spelling)

    if spelling in SYLLABIC_NASALS:
        return Syllable(
            spelling,
            SYLLABIC_NASAL_BASES.get(spelling, spelling),
            SYLLABIC_NASALS[spelling],
            syllabic_nasal=True,
        )

    # Bare finals are zero-initial syllables, e.g. 阿 `a`, 衣 `i`.
    # /ɦ/ is spelled `gh` (or `y-`/`w-` before high vowels), not bare.
    if spelling in FINAL_SET:
        return Syllable(spelling, "∅", spelling, zero_initial=True)

    zero = _zero_initial(spelling)
    if zero is not None:
        return zero

    for initial in INITIALS:
        if not spelling.startswith(initial):
            continue
        final = spelling[len(initial) :]
        if final in FINAL_SET:
            return Syllable(spelling, INITIAL_BASES.get(initial, initial), final)
        if initial in DIGRAPH_INITIALS:
            raise UnclassifiedFinal(spelling, final)
        break

    raise UnclassifiedFinal(spelling, spelling)


def classify_spelling(spelling: str) -> tuple[Syllable | None, str | None]:
    """Split ``spelling`` and return either the syllable or the error text."""
    try:
        return split(spelling), None
    except UnclassifiedFinal as error:
        return None, str(error)
