"""Validate content entries against the six-step admission and 13 checks (P11).

This validator implements the contract itself; it deliberately does not
read ``data/schema/item.yaml`` (that file is the human-facing format
contract, see docs/09-plan.md). Every error names the step or check
that failed so a build failure points straight at the defect.

Six-step admission (HC-5):

1. The traditional form has a reading in NGLI.
2. ``structure`` is ``syllable`` or ``compound``.
3. Diagnostic entries fill at least one coverage slot (``covers``).
4. ``span.template_id`` resolves in ``templates.yaml``.
5. At least one skill tag, formatted ``namespace:value``.
6. Every variant carries provenance.

The 13 checks refine the same data and are listed in ``CHECKS``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.dataset import SOURCES_BY_ID, DatasetError, locate
    from scripts.ngli import Dictionary
    from scripts.ngli import parse_file as parse_ngli
    from scripts.spelling import UnclassifiedFinal, split
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.dataset import SOURCES_BY_ID, DatasetError, locate
    from scripts.ngli import Dictionary
    from scripts.ngli import parse_file as parse_ngli
    from scripts.spelling import UnclassifiedFinal, split

SCHEMA_VERSION = 1
ITEM_SCHEMA_VERSION = 2
COMPOUND_MIN = 2
RANGE_POINTS = 2
REPO = Path(__file__).resolve().parents[1]
DEFAULT_WORDLIST = REPO / "packs" / "shanghainese" / "data" / "wordlist.yaml"
DEFAULT_TEMPLATES = REPO / "packs" / "shanghainese" / "data" / "templates.yaml"
DEFAULT_SKILLS = REPO / "packs" / "shanghainese" / "data" / "skills.yaml"

TONE8 = {
    "YinPing", "YangPing", "YinShang", "YangShang",
    "YinQu", "YangQu", "YinRu", "YangRu",
}
TO_TONE5 = {
    "YinPing": "YinPing",
    "YangPing": "YangQu",
    "YinShang": "YinQu",
    "YangShang": "YangQu",
    "YinQu": "YinQu",
    "YangQu": "YangQu",
    "YinRu": "YinRu",
    "YangRu": "YangRu",
}
TONE5 = {"YinPing", "YinQu", "YangQu", "YinRu", "YangRu"}
STRUCTURES = {"syllable", "compound"}
LAYERS = {"L1", "L2", "L3", "L4", "L5", "L6"}
MAX_VARIANTS = 3

CHECKS: tuple[str, ...] = (
    "id unique",
    "hanzi_trad has an NGLI reading",
    "structure in {syllable, compound}",
    "syllable iff one hanzi",
    "span range matches hanzi",
    "tone_class8 values valid",
    "tone5 matches the first tone_class8",
    "template_id resolves with matching curve length",
    "variants <= 3",
    "every variant has provenance",
    "skills non-empty and namespaced",
    "entry fills a coverage slot",
    "compound syllables match hanzi",
)


@dataclass(frozen=True)
class Context:
    """Everything validation needs from the data files."""

    dictionary: Dictionary
    templates: dict[str, dict[str, Any]]
    skills: set[str] | None


class EntryError(ValueError):
    """One validation failure with its step and location."""

    def __init__(self, entry_id: str, step: str, message: str) -> None:
        super().__init__(f"{entry_id}: [{step}] {message}")
        self.entry_id = entry_id
        self.step = step
        self.message = message


def load_context(
    *,
    reference: Path | None = None,
    cache: Path | None = None,
    templates_path: Path = DEFAULT_TEMPLATES,
    skills_path: Path = DEFAULT_SKILLS,
) -> Context:
    """Load NGLI, templates and (when present) the skill registry."""
    ngli_path, _ = locate(SOURCES_BY_ID["ngli"], reference=reference, cache=cache)
    dictionary = parse_ngli(ngli_path)
    template_doc = yaml.safe_load(templates_path.read_text(encoding="utf-8"))
    templates = {item["id"]: item for item in template_doc["templates"]}
    skills: set[str] | None = None
    if skills_path.exists():
        skill_doc = yaml.safe_load(skills_path.read_text(encoding="utf-8"))
        skills = {item["id"] for item in skill_doc.get("skills", [])}
    return Context(dictionary=dictionary, templates=templates, skills=skills)


def _ngli_readings(dictionary: Dictionary) -> dict[str, set[str]]:
    readings: dict[str, set[str]] = {}
    for entry in dictionary.entries:
        readings.setdefault(entry.hanzi, set()).add(entry.spelling)
    return readings


def _check_reading(entry: dict[str, Any], readings: dict[str, set[str]], fail: Any) -> None:
    hanzi_trad = str(entry.get("hanzi_trad") or "")
    if not hanzi_trad:
        fail("step 1", "missing hanzi_trad")
        return
    if entry.get("structure") == "syllable":
        if hanzi_trad not in readings:
            fail("step 1", f"hanzi_trad {hanzi_trad!r} has no NGLI reading")
            return
        tokens = str(entry.get("roman", {}).get("text", "")).split()
        if tokens and tokens[0] not in readings[hanzi_trad]:
            fail("step 1", f"roman {tokens[0]!r} is not a reading of {hanzi_trad!r}")
        return
    # Compound: every character must have its own NGLI reading.
    missing = [char for char in hanzi_trad if char not in readings]
    if missing:
        fail("step 1", f"characters {missing!r} have no NGLI reading")


def _check_shape(entry: dict[str, Any], fail: Any) -> None:
    structure = entry.get("structure")
    hanzi = str(entry.get("hanzi", ""))
    if structure not in STRUCTURES:
        fail("step 2", f"structure {structure!r} is not one of {sorted(STRUCTURES)}")
    if structure == "syllable" and len(hanzi) != 1:
        fail("check 4", f"syllable entry has {len(hanzi)} characters")
    if structure == "compound" and len(hanzi) < COMPOUND_MIN:
        fail("check 4", "compound entry has fewer than two characters")
    span = entry.get("span") or {}
    span_range = span.get("range")
    if (
        not isinstance(span_range, list)
        or len(span_range) != RANGE_POINTS
        or span_range != [0, len(hanzi)]
    ):
        fail("check 5", f"span.range {span_range!r} must be [0, {len(hanzi)}]")


def _check_tones(entry: dict[str, Any], fail: Any) -> list[str]:
    hanzi = str(entry.get("hanzi", ""))
    tone8 = entry.get("tone_class8") or []
    if not tone8 or any(tone not in TONE8 for tone in tone8):
        fail("check 6", f"tone_class8 {tone8!r} contains invalid values")
    if len(tone8) != len(hanzi):
        fail("check 6", f"tone_class8 has {len(tone8)} items for {len(hanzi)} characters")
    tone5 = entry.get("tone5")
    if tone5 not in TONE5:
        fail("check 7", f"tone5 {tone5!r} is not a surface tone")
    elif tone8 and tone8[0] in TO_TONE5 and TO_TONE5[tone8[0]] != tone5:
        fail("check 7", f"tone5 {tone5!r} does not merge from {tone8[0]!r}")
    return tone8


def _check_template(entry: dict[str, Any], context: Context, fail: Any) -> None:
    hanzi = str(entry.get("hanzi", ""))
    span = entry.get("span") or {}
    template_id = span.get("template_id")
    template = context.templates.get(str(template_id))
    if template is None:
        fail("step 4", f"template_id {template_id!r} does not resolve")
    elif template.get("n") != len(hanzi):
        fail(
            "check 8",
            f"template {template_id!r} has n={template.get('n')} for {len(hanzi)} characters",
        )


def _check_variants_and_skills(entry: dict[str, Any], context: Context, fail: Any) -> None:
    variants = entry.get("variants") or []
    if len(variants) > MAX_VARIANTS:
        fail("check 9", f"{len(variants)} variants exceeds {MAX_VARIANTS}")
    for index, variant in enumerate(variants):
        if not variant.get("provenance"):
            fail("step 6", f"variant {index} has no provenance")

    skills = entry.get("skills") or []
    if not skills:
        fail("step 5", "no skill tags")
    for skill in skills:
        if not isinstance(skill, str) or ":" not in skill:
            fail("check 11", f"skill {skill!r} is not namespace:value")
        elif context.skills is not None and skill not in context.skills:
            fail("check 11", f"skill {skill!r} is not in skills.yaml")


def _check_coverage(entry: dict[str, Any], fail: Any) -> None:
    if entry.get("origin") == "teaching":
        # Teaching reading entries exist to back lexicon references; they
        # are admitted by scenario/learnability, not by a coverage slot
        # (HC-5 step 3, PS4 check 12).
        word_ids = entry.get("word_ids") or []
        if not entry.get("word_id") or not word_ids:
            fail("teaching", "teaching entry must name the words it backs")
        return
    covers = entry.get("covers") or []
    if not covers:
        fail("step 3", "entry fills no coverage slot")
    for cover in covers:
        layer = str(cover).split(":", 1)[0]
        if layer not in LAYERS:
            fail("check 12", f"cover {cover!r} uses an unknown layer")


def _check_syllables(entry: dict[str, Any], fail: Any) -> None:
    hanzi = str(entry.get("hanzi", ""))
    if entry.get("structure") != "compound":
        return
    syllables = entry.get("syllables") or []
    if len(syllables) != len(hanzi):
        fail("check 13", f"syllables {len(syllables)} != hanzi {len(hanzi)}")
    for index, syllable in enumerate(syllables):
        missing = {"hanzi", "roman", "initial", "final", "tone_class8"} - set(syllable)
        if missing:
            fail("check 13", f"syllable {index} missing {sorted(missing)}")
            continue
        if syllable["tone_class8"] not in TONE8:
            fail("check 13", f"syllable {index} has invalid tone_class8")
        try:
            parsed = split(syllable["roman"])
        except UnclassifiedFinal as error:
            fail("check 13", f"syllable {index}: {error}")
            continue
        if syllable["initial"] != parsed.initial:
            fail(
                "check 13",
                f"syllable {index} initial {syllable['initial']!r} != {parsed.initial!r}",
            )


def _validate_entry(
    entry: dict[str, Any], context: Context, readings: dict[str, set[str]]
) -> list[EntryError]:
    errors: list[EntryError] = []
    entry_id = str(entry.get("id", "<missing id>"))

    def fail(step: str, message: str) -> None:
        errors.append(EntryError(entry_id, step, message))

    _check_reading(entry, readings, fail)
    _check_shape(entry, fail)
    _check_tones(entry, fail)
    _check_template(entry, context, fail)
    _check_variants_and_skills(entry, context, fail)
    _check_coverage(entry, fail)
    _check_syllables(entry, fail)
    return errors


def validate_document(document: dict[str, Any], context: Context) -> list[EntryError]:
    """Validate every entry; returns all failures, sorted by entry id."""
    if document.get("schema_version") != SCHEMA_VERSION:
        return [EntryError("<document>", "schema", f"schema_version must be {SCHEMA_VERSION}")]
    entries = document.get("entries")
    if not isinstance(entries, list):
        return [EntryError("<document>", "schema", "missing entries list")]

    readings = _ngli_readings(context.dictionary)
    errors: list[EntryError] = []
    seen: set[str] = set()
    for entry in entries:
        entry_id = str(entry.get("id", ""))
        if not entry_id.startswith("w") or not entry_id[1:].isdigit():
            errors.append(EntryError(entry_id or "<missing>", "check 1", "id must look like w0001"))
        if entry_id in seen:
            errors.append(EntryError(entry_id, "check 1", "duplicate id"))
        seen.add(entry_id)
        errors.extend(_validate_entry(entry, context, readings))
    errors.sort(key=lambda error: (error.entry_id, error.step, error.message))
    return errors


def load_wordlist(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise EntryError("<document>", "schema", "wordlist root must be a mapping")
    return data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="validate a wordlist file")
    validate.add_argument("path", nargs="?", type=Path, default=DEFAULT_WORDLIST)
    validate.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATES)
    validate.add_argument("--skills", type=Path, default=DEFAULT_SKILLS)
    validate.add_argument("--reference-dir", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "validate":
        return 2
    try:
        context = load_context(
            reference=args.reference_dir,
            templates_path=args.templates,
            skills_path=args.skills,
        )
        document = load_wordlist(args.path)
    except (EntryError, DatasetError, OSError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    errors = validate_document(document, context)
    if errors:
        for problem in errors:
            print(f"error: {problem}", file=sys.stderr)
        print(f"failed: {len(errors)} problem(s)", file=sys.stderr)
        return 1
    print(f"ok: {len(document['entries'])} entries pass six-step admission and 13 checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
