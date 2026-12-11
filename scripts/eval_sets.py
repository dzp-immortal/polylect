"""Generate the three evaluation splits from the tone templates (T20).

The engine must not read YAML or know a language name (HC-10), so the
splits are exported as plain TSV:

    engine/tests/eval/development.tsv   40 samples (10 templates x 4)
    engine/tests/eval/frozen.tsv        20 samples (4 templates x 5)
    engine/tests/eval/transfer.tsv      20 samples (4 templates x 5)
    engine/tests/eval/fingerprints.txt  content digest of each split

Templates 16-24 are held in reserve: they are not in any split, so a
later template update (P6, T31) can extend the sets without touching a
frozen sample. Assignment is by template index, never by measured
result, so the split cannot be tuned after the fact.

Each sample is a template curve plus a variant:

    clean                  the template itself (a positive)
    f0_resynthesis-high    register raised 6 semitones
    f0_resynthesis-invert  contour flipped
    time_stretch           uniform 1.4x stretch
    de_check               checked coda removed, then 1.5x

The real-recording column of PR22 is added in G6 (D70); these splits
carry no human audio on purpose.

Run from the repository root:

    python3 scripts/eval_sets.py
    python3 scripts/eval_sets.py --check
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "packs" / "shanghainese" / "data" / "templates.yaml"
OUTPUT = ROOT / "engine" / "tests" / "eval"
EXPECTED_TEMPLATES = 25
SPLITS = (
    ("development", 0, 8, 40),
    ("frozen", 8, 12, 20),
    ("transfer", 12, 16, 20),
)
VARIANTS = (
    ("clean", "-"),
    ("f0_resynthesis-high", "ToneRegisterWrong"),
    ("f0_resynthesis-invert", "ToneContourWrong"),
    ("time_stretch", "DurationWrong"),
    ("de_check", "EnteringMissing"),
)


def load_templates(path: Path) -> list[dict[str, Any]]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    templates: list[dict[str, Any]] = data.get("templates", [])
    if len(templates) != EXPECTED_TEMPLATES:
        raise SystemExit(
            f"expected {EXPECTED_TEMPLATES} templates, got {len(templates)}"
        )
    return templates


def render_split(templates: list[dict[str, Any]], start: int, stop: int) -> str:
    lines = ["# template\tunits\tvariant\texpected\tcurve"]
    for template in templates[start:stop]:
        identifier = str(template["id"])
        units = int(template["n"])
        median = [float(value) for value in template["median"]]
        if len(median) != units * 2:
            raise SystemExit(f"{identifier}: median has {len(median)} points for n={units}")
        curve = ",".join(f"{value:.6f}" for value in median)
        for variant, expected in VARIANTS:
            lines.append(f"{identifier}\t{units}\t{variant}\t{expected}\t{curve}")
    return "\n".join(lines) + "\n"


def fnv1a64(text: str) -> str:
    digest = 0xCBF29CE484222325
    for byte in text.encode("utf-8"):
        digest ^= byte
        digest = (digest * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{digest:016x}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--templates", type=Path, default=TEMPLATES)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    templates = load_templates(args.templates)
    args.out.mkdir(parents=True, exist_ok=True)
    failed = False
    fingerprints = []
    for name, start, stop, expected in SPLITS:
        text = render_split(templates, start, stop)
        rows = [line for line in text.splitlines() if line and not line.startswith("#")]
        if len(rows) != expected:
            print(f"error: {name} has {len(rows)} samples, expected {expected}")
            failed = True
        path = args.out / f"{name}.tsv"
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        fingerprints.append(f"{name}.tsv sha256={digest} fnv1a64={fnv1a64(text)}")
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                print(f"error: {path} is stale; run scripts/eval_sets.py")
                failed = True
        else:
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)} ({len(rows)} samples)")
    fingerprint_path = args.out / "fingerprints.txt"
    fingerprint_text = "\n".join(fingerprints) + "\n"
    if args.check:
        if (
            not fingerprint_path.exists()
            or fingerprint_path.read_text(encoding="utf-8") != fingerprint_text
        ):
            print(f"error: {fingerprint_path} is stale; run scripts/eval_sets.py")
            failed = True
    else:
        fingerprint_path.write_text(fingerprint_text, encoding="utf-8")
        print(f"wrote {fingerprint_path.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
