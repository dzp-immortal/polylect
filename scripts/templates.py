"""Generate ``packs/shanghainese/data/templates.yaml`` (P07).

Twenty-five templates: five citation templates (n=1) taken from the
inventory's surface tones, plus twenty broad-sandhi cells (5 tone5 x 4
lengths) taken from the sandhi table.

The five-level curves are converted to a semitone pitch curve with the
temporary mapping ``(level - 3) * 3``. That mapping is recorded in the
document as ``mapping_source``; P2 replaces it with a corpus-calibrated
one. Distribution fields are the median plus a fixed +/-2.5 semitone
band (D41, drift budget) until speaker data exists.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.inventory import TONES5
    from scripts.sandhi import LENGTHS, TONE5, Cell, broad_sandhi, tone5_to_shape
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.inventory import TONES5
    from scripts.sandhi import LENGTHS, TONE5, Cell, broad_sandhi, tone5_to_shape

SCHEMA_VERSION = 1
OUTPUT = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data" / "templates.yaml"

SEMITONE_STEP = 3
BAND = 2.5
MAPPING_SOURCE = (
    "temporary: (level - 3) * 3, D29; p05/p95 = median +/- 2.5 semitones (D41, drift budget); "
    "P2 recalibrates against corpus"
)
SOURCE = "literature"
N_SPEAKERS = 0

TEMPLATE_COUNT = 25
_WEIGHT_TOLERANCE = 1e-6


class TemplateError(ValueError):
    """Raised when a template document violates its contract."""


def _pitch(levels: Sequence[int]) -> list[float]:
    """Five-level integers to semitones, e.g. 5 -> +6.0, 3 -> 0.0."""
    return [float((level - 3) * SEMITONE_STEP) for level in levels]


def _distribution(
    points: Sequence[tuple[int, int]],
) -> tuple[list[float], list[float], list[float]]:
    """Flatten a curve into median/p05/p95 pitch curves of length 2n."""
    levels: list[int] = []
    for start, end in points:
        levels.extend((start, end))
    median = _pitch(levels)
    p05 = [value - BAND for value in median]
    p95 = [value + BAND for value in median]
    return median, p05, p95


def _single(tone5: str, name: str, contour: tuple[int, int]) -> dict[str, Any]:
    median, p05, p95 = _distribution([contour])
    return {
        "id": f"{tone5}-1",
        "tone5": tone5,
        "n": 1,
        "shape": None,
        "tone_kind": "citation",
        "variants": [
            {
                "curve": [list(contour)],
                "weight": 1.0,
                "provenance": f"literature:{name} citation contour",
            }
        ],
        "median": median,
        "p05": p05,
        "p95": p95,
        "n_speakers": N_SPEAKERS,
        "source": SOURCE,
    }


def _multi(tone5: str, n: int, cell: Cell) -> dict[str, Any]:
    median, p05, p95 = _distribution(cell.curves[0].points)
    template: dict[str, Any] = {
        "id": f"{tone5}-{n}",
        "tone5": tone5,
        "n": n,
        "shape": tone5_to_shape()[tone5],
        "tone_kind": "sandhi",
        "variants": [
            {
                "curve": curve.as_lists(),
                "weight": curve.weight,
                "provenance": curve.provenance,
            }
            for curve in cell.curves
        ],
        "median": median,
        "p05": p05,
        "p95": p95,
        "n_speakers": N_SPEAKERS,
        "source": SOURCE,
    }
    if cell.unresolved:
        template["unresolved"] = cell.unresolved
    if cell.unresolved_note:
        template["unresolved_note"] = cell.unresolved_note
    return template


def build() -> dict[str, Any]:
    """Assemble all 25 templates deterministically."""
    contours = {symbol: contour for symbol, _name, contour, _merged in TONES5}
    templates: list[dict[str, Any]] = []
    for tone5 in TONE5:
        name = next(row[1] for row in TONES5 if row[0] == tone5)
        templates.append(_single(tone5, name, contours[tone5]))
        for n in LENGTHS:
            templates.append(_multi(tone5, n, broad_sandhi(tone5, n)))
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/templates.py",
        "source": "packs/shanghainese/linguistics.md A4-A5",
        "mapping_source": MAPPING_SOURCE,
        "templates": templates,
    }


def _check_header(templates: list[dict[str, Any]], errors: list[str]) -> None:
    if len(templates) != TEMPLATE_COUNT:
        errors.append(f"expected {TEMPLATE_COUNT} templates, got {len(templates)}")
    seen: set[str] = set()
    for template in templates:
        template_id = template.get("id", "")
        if template_id in seen:
            errors.append(f"duplicate template id {template_id}")
        seen.add(template_id)


def _check_variants(template: dict[str, Any], errors: list[str]) -> None:
    template_id = template.get("id", "")
    n = template.get("n")
    variants = template.get("variants") or []
    if not variants:
        errors.append(f"template {template_id}: no variants")
        return
    for variant in variants:
        if len(variant["curve"]) != n:
            errors.append(f"template {template_id}: curve length != {n}")
        if not variant.get("provenance"):
            errors.append(f"template {template_id}: variant without provenance")
    weight = sum(float(variant["weight"]) for variant in variants)
    weight += float(template.get("unresolved", 0.0))
    if abs(weight - 1.0) > _WEIGHT_TOLERANCE:
        errors.append(f"template {template_id}: weights sum to {weight}, expected 1.0")


def _check_kind(template: dict[str, Any], errors: list[str]) -> None:
    template_id = template.get("id", "")
    if template.get("n") == 1:
        if template.get("shape") is not None:
            errors.append(f"template {template_id}: single syllable must have null shape")
        if template.get("tone_kind") != "citation":
            errors.append(f"template {template_id}: n=1 must be citation")
        return
    if not template.get("shape"):
        errors.append(f"template {template_id}: multi-syllable needs a shape")
    if template.get("tone_kind") != "sandhi":
        errors.append(f"template {template_id}: n>1 must be sandhi")


def _check_distribution(template: dict[str, Any], errors: list[str]) -> None:
    template_id = template.get("id", "")
    n = int(template.get("n") or 0)
    for field in ("median", "p05", "p95"):
        curve = template.get(field)
        if not isinstance(curve, list) or len(curve) != 2 * n:
            errors.append(f"template {template_id}: {field} must have length {2 * n}")
        elif not all(isinstance(value, float) for value in curve):
            errors.append(f"template {template_id}: {field} must hold floats")
    if template.get("source") not in {"literature", "wenetspeech-wu"}:
        errors.append(f"template {template_id}: bad source {template.get('source')!r}")
    if template.get("source") == "literature" and template.get("n_speakers") != 0:
        errors.append(f"template {template_id}: literature templates need n_speakers=0")


def validate(document: dict[str, Any]) -> list[str]:
    """Return contract violations; empty means valid."""
    errors: list[str] = []
    templates = document.get("templates", [])
    _check_header(templates, errors)
    for template in templates:
        template_id = template.get("id", "")
        tone5 = template.get("tone5")
        n = template.get("n")
        if template_id != f"{tone5}-{n}":
            errors.append(f"template {template_id}: id does not match {tone5}-{n}")
        _check_variants(template, errors)
        _check_kind(template, errors)
        _check_distribution(template, errors)

    if "mapping_source" not in document:
        errors.append("document must record mapping_source")
    return errors


def write(document: dict[str, Any], path: Path) -> None:
    """Write YAML with sorted keys so output is byte-identical."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="validate without writing")
    args = parser.parse_args(argv)

    document = build()
    errors = validate(document)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1

    if args.check:
        print(f"ok: templates valid ({len(document['templates'])} templates)")
        return 0

    write(document, args.output)
    print(f"ok: wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
