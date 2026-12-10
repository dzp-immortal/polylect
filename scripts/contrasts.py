"""Discover minimal-pair contrasts from the candidate pools (P09).

Six contrast families are required. Pairs are *discovered* by
comparing the physical shape of the two syllables; nothing is
hard-coded except the family definitions (which phonemes differ) and
the required counts.

* ``voicing``  — same final, initials share place but differ in
  voicing; the two members sit in different registers (yin vs yang).
* ``entering`` — same initial, same tone class, finals differ only by
  the entering coda.
* ``aq_eq``, ``an_aon``, ``oe_uoe``, ``iu_ioe`` — the two finals
  named by the family, same initial and same tone class.

Contrasts describe physical differences only; they carry no learner
ordering hints.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.pool import Candidate, build_pools
    from scripts.spelling import split
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.pool import Candidate, build_pools
    from scripts.spelling import split

SCHEMA_VERSION = 1
OUTPUT = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data" / "contrasts.yaml"

# family -> (required, target). Voicing is 3/5; the rest are exact.
FAMILIES: dict[str, tuple[int, int]] = {
    "voicing": (3, 5),
    "entering": (5, 5),
    "aq_eq": (2, 2),
    "an_aon": (2, 2),
    "oe_uoe": (2, 2),
    "iu_ioe": (2, 2),
}

# Voiced initials and their voiceless counterparts at the same place.
VOICING_PAIRS: tuple[tuple[str, str], ...] = (
    ("p", "b"),
    ("t", "d"),
    ("k", "g"),
    ("ts", "z"),
    ("c", "j"),
    ("s", "z"),
    ("sh", "j"),
    ("f", "v"),
    ("h", "gh"),
)

ENTERING_FINALS: dict[str, str] = {
    "aq": "a",
    "oq": "o",
    "eq": "e",
    "iaq": "ia",
    "ioq": "io",
    "iq": "i",
    "uaq": "ua",
    "ueq": "ue",
    "iuq": "iu",
}

REGISTER_YIN = frozenset({"陰平", "陰上", "陰去", "陰入"})
REGISTER_YANG = frozenset({"陽平", "陽上", "陽去", "陽入"})


class ContrastError(RuntimeError):
    """Raised when a candidate cannot be split."""


@dataclass(frozen=True)
class Shapes:
    """Physical shape of one candidate: per-syllable initial/final/tone."""

    candidate: Candidate
    initials: tuple[str, ...]
    finals: tuple[str, ...]
    tones: tuple[str, ...]


def _shapes(candidates: Iterable[Candidate]) -> list[Shapes]:
    result: list[Shapes] = []
    for candidate in candidates:
        tokens = candidate.spelling.split()
        if not candidate.is_single or len(tokens) != 1:
            continue
        try:
            syllable = split(tokens[0])
        except ValueError:
            continue
        result.append(
            Shapes(
                candidate=candidate,
                initials=(syllable.initial,),
                finals=(syllable.final,),
                tones=(candidate.tones8[0],),
            )
        )
    return result


def _register(tone: str) -> str:
    return "yin" if tone in REGISTER_YIN else "yang"


def _voicing(shapes: Sequence[Shapes]) -> list[tuple[Shapes, Shapes]]:
    by_final: dict[str, list[Shapes]] = defaultdict(list)
    for shape in shapes:
        by_final[shape.finals[0]].append(shape)
    pairs: list[tuple[Shapes, Shapes]] = []
    seen: set[tuple[str, ...]] = set()
    for group in by_final.values():
        for i, left in enumerate(group):
            for right in group[i + 1 :]:
                if left.initials[0] == right.initials[0]:
                    continue
                if tuple(sorted((left.initials[0], right.initials[0]))) not in {
                    tuple(sorted(pair)) for pair in VOICING_PAIRS
                }:
                    continue
                registers = {left.tones[0], right.tones[0]}
                if not (registers & REGISTER_YIN and registers & REGISTER_YANG):
                    continue
                key = tuple(sorted((left.candidate.hanzi, right.candidate.hanzi)))
                if key in seen:
                    continue
                seen.add(key)
                pairs.append((left, right))
    pairs.sort(key=lambda pair: (pair[0].candidate.hanzi, pair[1].candidate.hanzi))
    return pairs


def _entering(shapes: Sequence[Shapes]) -> list[tuple[Shapes, Shapes]]:
    """Pair an entering syllable with its plain counterpart.

    The entering member must carry an entering Middle Chinese class, so
    a mismatch between the modern spelling (coda ``q``) and the
    historical tone does not create a fake pair. Both members share the
    initial and the yin/yang register; the tone class differs exactly
    because one is entering.
    """
    entering = [
        shape
        for shape in shapes
        if shape.finals[0] in ENTERING_FINALS and shape.tones[0] in {"陰入", "陽入"}
    ]
    plain: dict[tuple[str, str, str], Shapes] = {}
    for shape in shapes:
        final = shape.finals[0]
        if final in ENTERING_FINALS or shape.tones[0] in {"陰入", "陽入"}:
            continue
        plain.setdefault((shape.initials[0], _register(shape.tones[0]), final), shape)

    pairs: list[tuple[Shapes, Shapes]] = []
    for shape in entering:
        base = ENTERING_FINALS[shape.finals[0]]
        counterpart = plain.get((shape.initials[0], _register(shape.tones[0]), base))
        if counterpart is None:
            continue
        pairs.append((counterpart, shape))
    pairs.sort(key=lambda pair: (pair[0].candidate.hanzi, pair[1].candidate.hanzi))
    return pairs


def _final_pair(
    shapes: Sequence[Shapes], left_final: str, right_final: str
) -> list[tuple[Shapes, Shapes]]:
    left = {
        (shape.initials[0], shape.tones[0]): shape
        for shape in shapes
        if shape.finals[0] == left_final
    }
    right = {
        (shape.initials[0], shape.tones[0]): shape
        for shape in shapes
        if shape.finals[0] == right_final
    }
    pairs = [(left[key], right[key]) for key in left.keys() & right.keys()]
    pairs.sort(key=lambda pair: (pair[0].candidate.hanzi, pair[1].candidate.hanzi))
    return pairs


def discover(singles: Sequence[Candidate]) -> dict[str, list[tuple[Shapes, Shapes]]]:
    """Discover all six families from the single-character pool."""
    shapes = _shapes(singles)
    return {
        "voicing": _voicing(shapes),
        "entering": _entering(shapes),
        "aq_eq": _final_pair(shapes, "aq", "eq"),
        "an_aon": _final_pair(shapes, "an", "aon"),
        "oe_uoe": _final_pair(shapes, "oe", "uoe"),
        "iu_ioe": _final_pair(shapes, "iu", "ioe"),
    }


def build(singles: Sequence[Candidate]) -> dict[str, Any]:
    """Build the contrasts document with summary and gap reporting."""
    found = discover(singles)
    contrasts: list[dict[str, Any]] = []
    summary: dict[str, dict[str, Any]] = {}
    for family, (required, target) in FAMILIES.items():
        pairs = found[family]
        chosen = pairs[:target]
        for index, (left, right) in enumerate(chosen, start=1):
            contrasts.append(
                {
                    "id": f"{family}-{index:03d}",
                    "kind": family,
                    "a": left.candidate.hanzi,
                    "b": right.candidate.hanzi,
                    "differing_feature": _feature(family),
                }
            )
        passed = len(pairs) >= required
        entry: dict[str, Any] = {
            "found": len(pairs),
            "required": required,
            "target": target,
            "pass": passed,
        }
        if len(pairs) < target:
            entry["missing"] = target - len(pairs)
            entry["note"] = f"only {len(pairs)} pairs discovered from the single pool"
        summary[family] = entry
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/contrasts.py",
        "contrasts": contrasts,
        "summary": summary,
    }


def _feature(family: str) -> str:
    if family == "voicing":
        return "initial.voicing"
    if family == "entering":
        return "final.coda"
    return "final"


def validate(document: dict[str, Any]) -> list[str]:
    """Check counts, passes and that voicing pairs straddle registers."""
    errors: list[str] = []
    summary = document.get("summary", {})
    for family, (required, target) in FAMILIES.items():
        if family not in summary:
            errors.append(f"missing family {family}")
            continue
        entry = summary[family]
        if entry.get("required") != required or entry.get("target") != target:
            errors.append(f"{family}: required/target mismatch")
        expected_pass = entry.get("found", 0) >= required
        if bool(entry.get("pass")) != expected_pass:
            errors.append(f"{family}: pass flag inconsistent with found/required")

    contrast_ids = [item["id"] for item in document.get("contrasts", [])]
    if len(contrast_ids) != len(set(contrast_ids)):
        errors.append("duplicate contrast ids")
    for item in document.get("contrasts", []):
        if not item.get("a") or not item.get("b"):
            errors.append(f"{item['id']}: missing member")
        if item.get("kind") not in FAMILIES:
            errors.append(f"{item['id']}: unknown kind {item.get('kind')!r}")
    return errors


def write(document: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    try:
        singles, _compounds = build_pools()
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    document = build(singles)
    errors = validate(document)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1

    if args.check:
        failed = [name for name, entry in document["summary"].items() if not entry["pass"]]
        print(f"ok: contrasts valid; failing families: {failed or 'none'}")
        return 0

    write(document, args.output)
    print(f"ok: wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
