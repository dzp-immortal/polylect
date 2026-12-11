"""Build the skill registry and the placement baseline contract (P18).

The registry is data: roughly 30-50 pronunciation skill cells plus the
lexical, construction and pragmatic cells the pack needs. Every skill
id must resolve, prerequisites must be real and acyclic, and the
baseline only references content that already exists in the word list
(PR2, PR25, PS9).

Design notes:

* Pronunciation cells follow docs/14-skill-model.md section 5.2:
  5 surface tones x 3 positions, 8 tone-class identifications, 2
  entering cells, 5 voicing pairs, 4 final-merge groups x 2 directions,
  2 rhythm cells.
* The baseline is ``Placement + Test`` only. It is a short subset:
  perception, word retrieval and production. It carries no profile,
  age, native language or error-prior fields; Unseen is derived from
  the absence of an attempt, never from background inference.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
MIN_SKILLS = 30
MAX_SKILLS = 50
REPO = Path(__file__).resolve().parents[1]
OUTPUT = REPO / "packs" / "shanghainese" / "data" / "skills.yaml"
WORDLIST = REPO / "packs" / "shanghainese" / "data" / "wordlist.yaml"
SCENARIOS = REPO / "packs" / "shanghainese" / "data" / "scenarios.yaml"

LAYERS = ("pronunciation", "lexical", "construction", "pragmatic")
EVIDENCE_KINDS = ("acoustic", "lexical", "construction", "receptive", "pragmatic")
TONE5 = ("YinPing", "YinQu", "YangQu", "YinRu", "YangRu")
TONE8 = (
    "YinPing",
    "YangPing",
    "YinShang",
    "YangShang",
    "YinQu",
    "YangQu",
    "YinRu",
    "YangRu",
)
POSITIONS = ("single", "first", "second")
VOICING = ("p/b", "t/d", "k/g", "ts/z", "c/j")
FINAL_GROUPS = (
    ("aq", "eq"),
    ("an", "aon"),
    ("oe", "uoe"),
    ("iu", "ioe"),
)
TONE_LABELS = {
    "YinPing": "阴平",
    "YinQu": "阴去",
    "YangQu": "阳去",
    "YinRu": "阴入",
    "YangRu": "阳入",
}
POSITION_LABELS = {"single": "单字", "first": "首字", "second": "后续"}
TONE8_LABELS = {
    "YinPing": "阴平",
    "YangPing": "阳平",
    "YinShang": "阴上",
    "YangShang": "阳上",
    "YinQu": "阴去",
    "YangQu": "阳去",
    "YinRu": "阴入",
    "YangRu": "阳入",
}
FORBIDDEN_BASELINE_FIELDS = frozenset(
    {"profile", "age", "native_language", "l1", "error_prior", "background", "l1_profile"}
)
_VISITING = 1
_DONE = 2


class SkillError(ValueError):
    """Raised when the registry violates the PR2 contract."""


def _skill(
    skill_id: str, kind: str, label: str, prerequisites: Sequence[str] = ()
) -> dict[str, Any]:
    """One pronunciation cell; every cell in this pack uses acoustic evidence."""
    return {
        "id": skill_id,
        "layer": "pronunciation",
        "kind": kind,
        "label": label,
        "prerequisites": list(prerequisites),
        "evidence_kind": "acoustic",
    }


def build_skills() -> list[dict[str, Any]]:
    """Return the deterministic skill list."""
    skills: list[dict[str, Any]] = []

    # Perception cells come first: the tone and voicing cells depend on them.
    for tone in TONE5:
        skills.append(
            _skill(f"perception:tone:{tone}", "perception", f"{TONE_LABELS[tone]}调型辨识")
        )
    for tone in TONE5:
        skills.append(
            _skill(
                f"tone:{tone}:single",
                "tone",
                f"{TONE_LABELS[tone]}·单字",
                [f"perception:tone:{tone}"],
            )
        )
    for tone in TONE5:
        for position in ("first", "second"):
            skills.append(
                _skill(
                    f"tone:{tone}:{position}",
                    "tone",
                    f"{TONE_LABELS[tone]}·{POSITION_LABELS[position]}",
                    [f"tone:{tone}:single"],
                )
            )

    # Middle Chinese tone-class identification: an 8-way contrast.
    for tone in TONE8:
        skills.append(
            _skill(f"tone-class:{tone}", "tone-class", f"中古{TONE8_LABELS[tone]}辨识")
        )

    # Entering tone: the checked coda and its short duration.
    skills.append(_skill("entering:checked", "entering", "入声·塞尾"))
    skills.append(
        _skill("entering:short-duration", "entering", "入声·短促", ["entering:checked"])
    )

    # Voicing pairs: voiceless vs voiced initials across registers.
    for pair in VOICING:
        skills.append(_skill(f"voicing:{pair}", "voicing", f"清浊·{pair}"))

    # Final merges, both directions.
    for left, right in FINAL_GROUPS:
        skills.append(_skill(f"final:{left}/{right}", "final", f"韵母·{left}/{right}"))
        skills.append(_skill(f"final:{right}/{left}", "final", f"韵母·{right}/{left}"))

    # Rhythm: syllable timing and sandhi duration allocation.
    skills.append(_skill("rhythm:duration", "rhythm", "连读·时长分配"))
    skills.append(
        _skill("rhythm:sandhi", "rhythm", "连读·变调节奏", ["rhythm:duration"])
    )

    # Structural cells used by the word list today.
    skills.append(_skill("structure:syllable", "structure", "结构·单字"))
    skills.append(
        _skill(
            "structure:compound",
            "structure",
            "结构·多字词",
            ["structure:syllable"],
        )
    )
    return skills


def _first_entry(wordlist: dict[str, Any], structure: str, tone5: str | None = None) -> str:
    for entry in wordlist.get("entries", []):
        if entry.get("structure") != structure:
            continue
        if tone5 is not None and entry.get("tone5") != tone5:
            continue
        return str(entry["id"])
    raise SkillError(f"no {structure} entry found for tone5={tone5}")


def scenario_baseline(scenarios: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the comprehension and repair baseline over the scenarios.

    PR25 asks for `Comprehend` and `RepairRespond` scenario baselines as
    well as the word-level ones. They can only be built once the scenario
    data exists (P19), which is why the first baseline had three tasks.

    Each task targets the scenario's own dialogue, not a synthetic
    sentence: a comprehension question and a repair branch both belong to
    that scenario.
    """
    tasks: list[dict[str, Any]] = []
    for scenario in scenarios.get("scenarios", []):
        scenario_id = str(scenario["id"])
        pack = scenario.get("input_pack", {})
        questions = pack.get("comprehension_questions", [])
        # Repair is probed through the scenario's own strategies plus the
        # new-response turn, not through a synthetic branch kind.
        repairs = [str(item) for item in pack.get("repair_strategies", [])]
        repairs += [
            str(branch["id"])
            for branch in scenario.get("branches", [])
            if branch.get("kind") == "new_response"
        ]
        if questions:
            tasks.append(
                {
                    "id": f"bs-comprehend-{scenario_id}",
                    "family": "comprehension",
                    "exercise": "Comprehend",
                    "cue": "audio",
                    "target": scenario_id,
                    "skills": ["structure:compound"],
                    "purpose": "placement",
                    "mode": "test",
                    "scenario": scenario_id,
                    "items": list(questions),
                }
            )
        if repairs:
            tasks.append(
                {
                    "id": f"bs-repair-{scenario_id}",
                    "family": "repair",
                    "exercise": "RepairRespond",
                    "cue": "scenario",
                    "target": scenario_id,
                    "skills": ["rhythm:sandhi", "structure:compound"],
                    "purpose": "placement",
                    "mode": "test",
                    "scenario": scenario_id,
                    "items": repairs,
                }
            )
    return tasks


def baseline_tasks(
    wordlist: dict[str, Any], scenarios: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Return the short Placement + Test baseline.

    The baseline references existing word-list entries only. It covers
    perception (`TwoAfc`), word retrieval (`WordRecognize` with a
    meaning cue) and production (`MeaningProduce`). It does not attempt
    to cover every skill cell: the first baseline is a short subset by
    design (PR25).

    When the scenario data is available it also carries the
    `Comprehend` and `RepairRespond` tasks PR25 requires.
    """
    single = _first_entry(wordlist, "syllable", "YangQu")
    compound = _first_entry(wordlist, "compound")
    return [
        {
            "id": "bs-001",
            "family": "perception",
            "exercise": "TwoAfc",
            "cue": "audio",
            "target": single,
            "skills": ["perception:tone:YangQu"],
            "purpose": "placement",
            "mode": "test",
        },
        {
            "id": "bs-002",
            "family": "word",
            "exercise": "WordRecognize",
            "cue": "hanzi",
            "target": compound,
            "skills": ["structure:compound"],
            "purpose": "placement",
            "mode": "test",
        },
        {
            "id": "bs-003",
            "family": "production",
            "exercise": "MeaningProduce",
            "cue": "meaning",
            "target": single,
            "skills": ["tone:YangQu:single", "structure:syllable"],
            "purpose": "placement",
            "mode": "test",
        },
    ] + (scenario_baseline(scenarios) if scenarios is not None else [])


def build(
    wordlist: dict[str, Any],
    scenarios: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the complete skills document."""
    skills = build_skills()
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/skills.py",
        "skills": skills,
        "baseline": baseline_tasks(wordlist, scenarios),
    }


def _cycle_ids(graph: dict[str, list[str]]) -> list[str]:
    state: dict[str, int] = {}
    found: set[str] = set()

    def visit(node: str, path: list[str]) -> None:
        if state.get(node) == _DONE:
            return
        if state.get(node) == _VISITING:
            found.update(path[path.index(node) :])
            return
        state[node] = _VISITING
        for next_node in graph.get(node, []):
            visit(next_node, [*path, node])
        state[node] = _DONE

    for node in graph:
        visit(node, [])
    return sorted(found)


def _validate_skills(skills: list[dict[str, Any]], errors: list[str]) -> set[str]:
    known = {str(skill.get("id", "")) for skill in skills}
    graph: dict[str, list[str]] = {}
    for skill in skills:
        skill_id = str(skill.get("id", ""))
        layer = skill.get("layer")
        evidence = skill.get("evidence_kind")
        if layer not in LAYERS:
            errors.append(f"{skill_id}: invalid layer {layer!r}")
        if evidence not in EVIDENCE_KINDS:
            errors.append(f"{skill_id}: invalid evidence_kind {evidence!r}")
        if not skill.get("label"):
            errors.append(f"{skill_id}: missing label")
        prerequisites = [str(item) for item in skill.get("prerequisites", [])]
        graph[skill_id] = prerequisites
        for prerequisite in prerequisites:
            if prerequisite not in known:
                errors.append(f"{skill_id}: unknown prerequisite {prerequisite!r}")
    for skill_id in _cycle_ids(graph):
        errors.append(f"{skill_id}: prerequisite cycle")

    pronunciation = sum(1 for skill in skills if skill.get("layer") == "pronunciation")
    if not MIN_SKILLS <= pronunciation <= MAX_SKILLS:
        errors.append(f"pronunciation skills {pronunciation} outside {MIN_SKILLS}-{MAX_SKILLS}")
    return known


def _validate_wordlist(wordlist: dict[str, Any], known: set[str], errors: list[str]) -> None:
    for entry in wordlist.get("entries", []):
        for skill in entry.get("skills", []):
            if skill not in known:
                errors.append(f"{entry.get('id')}: unknown wordlist skill {skill!r}")


def _validate_baseline(
    baseline: list[dict[str, Any]],
    wordlist: dict[str, Any],
    known: set[str],
    errors: list[str],
    scenario_ids: set[str] | None = None,
) -> None:
    entry_ids = {str(entry.get("id")) for entry in wordlist.get("entries", [])}
    # Comprehension and repair tasks target a scenario, not a word-list
    # entry; both namespaces are checked.
    valid_targets = entry_ids | (scenario_ids or set())
    seen: set[str] = set()
    for task in baseline:
        task_id = str(task.get("id", ""))
        if task_id in seen:
            errors.append(f"{task_id}: duplicate baseline id")
        seen.add(task_id)
        if task.get("purpose") != "placement":
            errors.append(f"{task_id}: baseline purpose must be placement")
        if task.get("mode") != "test":
            errors.append(f"{task_id}: baseline mode must be test")
        if str(task.get("target")) not in valid_targets:
            errors.append(f"{task_id}: unknown baseline target {task.get('target')!r}")
        for skill in task.get("skills", []):
            if skill not in known:
                errors.append(f"{task_id}: unknown baseline skill {skill!r}")
        if not FORBIDDEN_BASELINE_FIELDS.isdisjoint(task):
            errors.append(f"{task_id}: baseline carries a profile or prior field")


def validate(
    document: dict[str, Any],
    wordlist: dict[str, Any],
    scenarios: dict[str, Any] | None = None,
) -> list[str]:
    """Return contract violations; an empty list means valid."""
    errors: list[str] = []
    skills = document.get("skills", [])
    ids = [skill.get("id", "") for skill in skills]
    if len(ids) != len(set(ids)):
        errors.append("duplicate skill ids")
    known = _validate_skills(skills, errors)
    _validate_wordlist(wordlist, known, errors)
    scenario_ids = {
        str(scenario["id"]) for scenario in (scenarios or {}).get("scenarios", [])
    }
    _validate_baseline(document.get("baseline", []), wordlist, known, errors, scenario_ids)
    return errors


def write(document: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )


def load_scenarios(path: Path = SCENARIOS) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SkillError(f"{path}: scenario root must be a mapping")
    return data


def load_wordlist(path: Path = WORDLIST) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SkillError(f"{path}: wordlist root must be a mapping")
    return data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate without writing")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST)
    parser.add_argument("--scenarios", type=Path, default=SCENARIOS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        wordlist = load_wordlist(args.wordlist)
        scenarios = load_scenarios(args.scenarios) if args.scenarios.is_file() else None
        document = build(wordlist, scenarios)
    except (OSError, SkillError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    errors = validate(document, wordlist, scenarios)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.check:
        families = sorted({str(task["family"]) for task in document["baseline"]})
        print(
            f"ok: {len(document['skills'])} skills, "
            f"{len(document['baseline'])} baseline tasks ({', '.join(families)})"
        )
        return 0
    write(document, args.out)
    print(f"ok: wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
