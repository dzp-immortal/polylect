"""Export tone-template curves as a language-agnostic fixture (T15).

The Rust engine must not parse YAML or know any language name (HC-10).
This script reads the generated ``templates.yaml`` and writes one line
per template to ``engine/tests/fixtures/tone_templates.tsv``:

    id<TAB>n<TAB>semitone,<semitone>,...

The semitones are the template's ``median`` field, already in relative
semitones; the whistle synthesiser only needs numbers.

Run from the repository root:

    python3 scripts/templates_fixture.py
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "packs" / "shanghainese" / "data" / "templates.yaml"
OUTPUT = ROOT / "engine" / "tests" / "fixtures" / "tone_templates.tsv"
EXPECTED = 25


def load(path: Path) -> list[dict[str, Any]]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    templates: list[dict[str, Any]] = data.get("templates", [])
    return templates


def rows(templates: list[dict[str, Any]]) -> list[tuple[str, int, list[float]]]:
    out: list[tuple[str, int, list[float]]] = []
    for template in templates:
        identifier = str(template["id"])
        units = int(template["n"])
        median = [float(value) for value in template["median"]]
        if len(median) != units * 2:
            raise SystemExit(f"{identifier}: median has {len(median)} points for n={units}")
        out.append((identifier, units, median))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--templates", type=Path, default=TEMPLATES)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()
    templates = load(args.templates)
    if len(templates) != EXPECTED:
        print(f"error: expected {EXPECTED} templates, got {len(templates)}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        for identifier, units, median in rows(templates):
            writer.writerow([identifier, units, ",".join(f"{value:.6f}" for value in median)])
    print(f"wrote {args.out.relative_to(ROOT)} ({len(templates)} templates)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
