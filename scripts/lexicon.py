"""Build the teaching lexicon, the diagnostic set and the lexical links (P14).

Three data files come out of this module:

* ``data/lexicon.yaml`` - 200-300 teaching words, each with a gloss and
  one or more reading-item references. The frequency source is still
  undecided (P17), so every ``frequency_rank`` is null.
* ``data/diagnostic-set.yaml`` - a separate vocabulary that keeps the
  six coverage layers reachable for diagnostics. It never counts toward
  the teaching quotas (PS7/D58).
* ``data/lexical-skill-links.yaml`` - the declarative word -> skill
  table. It is data, never a function pointer (HC-20).

Words come from the curated table in ``scripts/vocabulary.py``; this
module only assembles, resolves and reports. Nothing is guessed: an
item that does not resolve fails validation.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.ngli import parse_file as parse_ngli
    from scripts.pool import tone_lookup
    from scripts.qieyun import parse_file as parse_guangyun
    from scripts.vocabulary import (
        POS_VALUES,
        TeachingWord,
        load_qieyun5,
        resolve_words,
    )
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.ngli import parse_file as parse_ngli
    from scripts.pool import tone_lookup
    from scripts.qieyun import parse_file as parse_guangyun
    from scripts.vocabulary import (
        POS_VALUES,
        TeachingWord,
        load_qieyun5,
        resolve_words,
    )

SCHEMA_VERSION = 1
REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "packs" / "shanghainese" / "data"
LEXICON = DATA / "lexicon.yaml"
DIAGNOSTIC = DATA / "diagnostic-set.yaml"
LINKS = DATA / "lexical-skill-links.yaml"
WORDLIST = DATA / "wordlist.yaml"
SKILLS = DATA / "skills.yaml"
COVERAGE_REPORT = (
    Path.home() / "work" / "hobby" / "language" / "polylect" / "docs" / "coverage-report.md"
)

MIN_ENTRIES = 200
MAX_ENTRIES = 300
MAX_MONO_PERCENT = 40
WORD_MIN = 1
WORD_MAX = 4
RELATIONS = frozenset({"carrier", "minimal_pair", "context"})
QUOTA_KEYS = ("high_frequency", "scenario", "phonological")
COVERAGE_LAYERS = ("L1", "L2", "L3", "L4", "L5", "L6")

LAYER_BY_PREFIX = {
    "tone:": "L5",
    "perception:": "L5",
    "tone-class:": "L3",
    "entering:": "L3",
    "voicing:": "L6",
    "final:": "L1",
    "rhythm:": "L4",
    "structure:": "L4",
}


class LexiconError(ValueError):
    """Raised when the lexicon cannot be built."""


def _word_id(index: int) -> str:
    return f"lex{index:04d}"


def _is_word_id(value: object) -> bool:
    return isinstance(value, str) and value.startswith("lex") and value[3:].isdigit()


def _item_index(wordlist: Mapping[str, Any]) -> dict[tuple[str, str], str]:
    """Map (traditional hanzi, spelling) to the word-list entry id."""
    index: dict[tuple[str, str], str] = {}
    for entry in wordlist.get("entries", []):
        roman = entry.get("roman") or {}
        key = (str(entry.get("hanzi_trad", "")), str(roman.get("text", "")))
        index.setdefault(key, str(entry.get("id")))
    return index


def _coverage_entries(wordlist: Mapping[str, Any]) -> dict[str, list[str]]:
    """Collect which word-list entries cover each layer value."""
    coverage: dict[str, list[str]] = {layer: [] for layer in COVERAGE_LAYERS}
    for entry in wordlist.get("entries", []):
        for cover in entry.get("covers", []):
            layer = str(cover).split(":", 1)[0]
            if layer in coverage:
                coverage[layer].append(str(entry.get("id")))
    return coverage


def _classify(word: TeachingWord, coverage_hanzi: set[str]) -> list[str]:
    """Return every quota class a teaching word honestly satisfies.

    The frequency source is undecided, so "high_frequency" is never
    claimed. A word counts as "scenario" because it is curated for one
    of the six scenarios, and as "phonological" when all its characters
    are already published as coverage (pronunciation) items - that is,
    the word adds no new reading and is carried by the diagnostic
    inventory.
    """
    classes = ["scenario"]
    if all(reading.hanzi_trad in coverage_hanzi for reading in word.readings):
        classes.append("phonological")
    return classes


def _quota_summary(entries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    counts = {key: 0 for key in QUOTA_KEYS}
    for entry in entries:
        for key in entry["quota"]:
            counts[key] += 1
    total = len(entries)
    percent = {
        key: round(100 * value / total, 2) if total else 0.0 for key, value in counts.items()
    }
    return {
        "counts": counts,
        "percent": percent,
        "targets": {"high_frequency": 50, "scenario": 30, "phonological": 20},
        "note": (
            "词频源未定（P17），高频配额暂不作为硬门槛；"
            "一个词可同时计入场景词与音系覆盖词，不重复计入总数。"
        ),
    }


def _quota_gaps(entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Record every quota the lexicon does not meet, with a remedy."""
    summary = _quota_summary(entries)
    gaps: list[dict[str, Any]] = []
    for key in QUOTA_KEYS:
        target = summary["targets"][key]
        actual = summary["percent"][key]
        if actual >= target:
            continue
        reason = {
            "high_frequency": (
                "词频源未定（P17/PS13）；frequency_rank 一律 null，不伪造高频。"
            ),
            "phonological": (
                "音系覆盖由独立诊断词表承担（D58）；教学词按场景/可学性选，"
                "其读音条目多数是新增教学读音，不落在 100 条覆盖条目内。"
            ),
            "scenario": "场景词不足，需要补充场景用词。",
        }[key]
        remedy = {
            "high_frequency": "词频源落实后按 rank 重选，并回填 frequency_source。",
            "phonological": (
                "词频源落实后优先保留与覆盖条目重合的词；必要时从场景词中"
                "替换，不降低场景配额。"
            ),
            "scenario": "按六个场景的 can-do 补词，再重跑配额。",
        }[key]
        gaps.append(
            {"quota": key, "target": target, "actual": actual, "reason": reason, "remedy": remedy}
        )
    return gaps


def _entry(
    index: int,
    word: TeachingWord,
    item_index: Mapping[tuple[str, str], str],
) -> dict[str, Any]:
    resolved = [item_index[(reading.hanzi_trad, reading.spelling)] for reading in word.readings]
    return {
        "word_id": _word_id(index),
        "hanzi": word.hanzi,
        "gloss": word.gloss,
        "pos": word.pos,
        "items": list(dict.fromkeys(resolved)),
        "frequency_rank": None,
        "frequency_source": None,
        "scenarios": [word.scenario],
        "audio": None,
        "notes": None,
    }


def build(context: Mapping[str, Any]) -> dict[str, Any]:
    """Assemble the three documents from a word list and teaching words."""
    wordlist: Mapping[str, Any] = context["wordlist"]
    words: Sequence[TeachingWord] = context.get("teaching") or []
    item_index = _item_index(wordlist)

    coverage_hanzi = {
        str(entry.get("hanzi_trad"))
        for entry in wordlist.get("entries", [])
        if entry.get("origin") != "teaching"
    }
    entries: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for word in words:
        missing = [
            f"{reading.hanzi_trad}/{reading.spelling}"
            for reading in word.readings
            if (reading.hanzi_trad, reading.spelling) not in item_index
        ]
        if missing:
            skipped.append({"hanzi": word.hanzi, "reason": f"items missing: {missing}"})
            continue
        entry = _entry(len(entries) + 1, word, item_index)
        entry["quota"] = _classify(word, coverage_hanzi)
        entries.append(entry)

    mono = sum(1 for entry in entries if len(entry["hanzi"]) == 1)
    items_used = {item for entry in entries for item in entry["items"]}
    diagnostic = _diagnostic_document(wordlist)
    links = _links_document(entries, wordlist)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/lexicon.py",
        "source": {
            "frequency": "未定（P17）：frequency_rank 一律 null，不伪造",
            "selection": "场景词 + 音系覆盖词；高频配额等词频源确定后启用",
        },
        "entries": entries,
        "links": links,
        "diagnostic_set": diagnostic,
        "summary": {
            "total": len(entries),
            "mono_syllable": mono,
            "items_resolved": len(items_used),
            "items_missing": sorted(
                {
                    item
                    for entry in entries
                    for item in entry["items"]
                    if item not in item_index.values()
                }
            ),
            "quota": _quota_summary(entries),
            "gaps": _quota_gaps(entries),
            "skipped": skipped,
        },
    }


def _links_document(
    entries: Sequence[dict[str, Any]], wordlist: Mapping[str, Any]
) -> dict[str, Any]:
    """Build the declarative word -> skill table."""
    skills_by_item: dict[str, list[str]] = {}
    for entry in wordlist.get("entries", []):
        skills_by_item[str(entry.get("id"))] = list(entry.get("skills", []))
    links: list[dict[str, Any]] = []
    for entry in entries:
        skills: set[str] = set()
        for item in entry["items"]:
            skills.update(skills_by_item.get(item, []))
        tone_skills = sorted(skill for skill in skills if skill.startswith("tone:"))
        for skill in tone_skills or sorted(skills):
            links.append(
                {
                    "word_id": entry["word_id"],
                    "skill_id": skill,
                    "relation": "carrier",
                    "weight": 1.0,
                    "source": "scripts/lexicon.py",
                }
            )
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/lexicon.py",
        "links": links,
    }


def _diagnostic_document(wordlist: Mapping[str, Any]) -> dict[str, Any]:
    """Pick one coverage item per layer slot from the coverage entries.

    PS7 allows the two tables to reuse entries; only the quotas are
    counted separately, so teaching words are not excluded here.
    """
    coverage = _coverage_entries(wordlist)
    by_id = {str(entry.get("id")): entry for entry in wordlist.get("entries", [])}
    items: list[dict[str, Any]] = []
    coverage_map: dict[str, list[str]] = {}
    missing: dict[str, list[str]] = {}
    layer_targets = {
        "L1": _layer_values(wordlist, "L1"),
        "L2": _layer_values(wordlist, "L2"),
        "L3": _layer_values(wordlist, "L3"),
        "L4": _layer_values(wordlist, "L4"),
        "L5": _layer_values(wordlist, "L5"),
        "L6": _contrast_kinds(),
    }
    for layer in COVERAGE_LAYERS:
        covered: list[str] = []
        if layer == "L6":
            # Contrast pairs name their own items; they are not word-list
            # coverage, so record the families that contrasts.yaml found.
            contrast_items = _contrast_items()
            for value in layer_targets[layer]:
                if value in contrast_items:
                    covered.append(value)
                    items.extend(contrast_items[value])
            coverage_map[layer] = covered
            missing[layer] = sorted(set(layer_targets[layer]) - set(covered))
            continue
        for value in layer_targets[layer]:
            entry_id = _pick_entry(coverage[layer], by_id, value)
            if entry_id is None:
                continue
            entry = by_id[entry_id]
            covered.append(value)
            if entry_id not in {item["item_id"] for item in items}:
                items.append(
                    {
                        "item_id": entry_id,
                        "hanzi": entry.get("hanzi"),
                        "tone5": entry.get("tone5"),
                        "covers": list(entry.get("covers", [])),
                        "source": "wordlist.yaml",
                    }
                )
        coverage_map[layer] = covered
        expected = set(layer_targets[layer])
        missing[layer] = sorted(expected - set(covered))
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/lexicon.py",
        "note": "诊断词表独立于教学核心词表，不占其配额（PS7/D58）。",
        "items": items,
        "coverage": coverage_map,
        "missing": missing,
    }


def _contrast_items() -> dict[str, list[dict[str, Any]]]:
    """One diagnostic item per contrast family, naming the contrast id."""
    path = DATA / "contrasts.yaml"
    if not path.exists():
        return {}
    document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for contrast in document.get("contrasts", []):
        by_kind.setdefault(str(contrast.get("kind")), []).append(
            {
                "item_id": str(contrast.get("id")),
                "hanzi": f"{contrast.get('a')}/{contrast.get('b')}",
                "tone5": None,
                "covers": [f"L6:{contrast.get('kind')}"],
                "source": "contrasts.yaml",
            }
        )
    return by_kind


def _contrast_kinds() -> list[str]:
    """The six contrast families come from contrasts.yaml, not the word list."""
    path = DATA / "contrasts.yaml"
    if not path.exists():
        return []
    document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return sorted(document.get("summary", {}))


def _layer_values(wordlist: Mapping[str, Any], layer: str) -> list[str]:
    values: dict[str, None] = {}
    for entry in wordlist.get("entries", []):
        for cover in entry.get("covers", []):
            head, _, value = str(cover).partition(":")
            if head == layer:
                values.setdefault(value, None)
    return list(values)


def _pick_entry(
    candidates: Sequence[str], by_id: Mapping[str, Mapping[str, Any]], value: str
) -> str | None:
    for entry_id in candidates:
        entry = by_id.get(entry_id)
        if entry is None:
            continue
        if any(str(cover).endswith(f":{value}") for cover in entry.get("covers", [])):
            return entry_id
    return candidates[0] if candidates else None


def _validate_entry(entry: Mapping[str, Any], item_ids: set[str]) -> list[str]:
    errors: list[str] = []
    word_id = str(entry.get("word_id", ""))
    if not _is_word_id(word_id):
        errors.append(f"{word_id}: bad word id")
    hanzi = str(entry.get("hanzi", ""))
    if not WORD_MIN <= len(hanzi) <= WORD_MAX:
        errors.append(f"{word_id}: word length {len(hanzi)} outside {WORD_MIN}-{WORD_MAX}")
    if not entry.get("gloss"):
        errors.append(f"{word_id}: empty gloss")
    if entry.get("pos") is not None and entry.get("pos") not in POS_VALUES:
        errors.append(f"{word_id}: bad pos {entry.get('pos')!r}")
    items = entry.get("items") or []
    if not items:
        errors.append(f"{word_id}: no items")
    for item in items:
        if item not in item_ids:
            errors.append(f"{word_id}: item {item!r} does not resolve")
    rank = entry.get("frequency_rank")
    source = entry.get("frequency_source")
    if rank is not None and not source:
        errors.append(f"{word_id}: frequency_rank without frequency_source")
    if rank is None and source:
        errors.append(f"{word_id}: frequency_source without frequency_rank")
    return errors


def validate(document: Mapping[str, Any], item_ids: set[str]) -> list[str]:
    """Return contract violations for the teaching lexicon."""
    entries = document.get("entries", [])
    errors: list[str] = []
    if not MIN_ENTRIES <= len(entries) <= MAX_ENTRIES:
        errors.append(f"lexicon has {len(entries)} entries, expected {MIN_ENTRIES}-{MAX_ENTRIES}")
    ids = [entry.get("word_id") for entry in entries]
    if len(ids) != len(set(ids)):
        errors.append("duplicate word ids")
    mono = sum(1 for entry in entries if len(str(entry.get("hanzi", ""))) == 1)
    if entries and mono * 100 > len(entries) * MAX_MONO_PERCENT:
        errors.append(f"mono-syllable share {mono}/{len(entries)} exceeds {MAX_MONO_PERCENT}%")
    for entry in entries:
        errors.extend(_validate_entry(entry, item_ids))
    return errors


def validate_links(
    document: Mapping[str, Any],
    word_ids: set[str],
    skill_ids: set[str],
) -> list[str]:
    """Return contract violations for the lexical-skill link table."""
    errors: list[str] = []
    for link in document.get("links", []):
        word_id = str(link.get("word_id", ""))
        skill_id = str(link.get("skill_id", ""))
        if word_id not in word_ids:
            errors.append(f"{word_id}: link for an unknown word")
        if skill_id not in skill_ids:
            errors.append(f"{word_id}: link to unknown skill {skill_id!r}")
        if link.get("relation") not in RELATIONS:
            errors.append(f"{word_id}: bad relation {link.get('relation')!r}")
        weight = link.get("weight")
        if not isinstance(weight, int | float) or isinstance(weight, bool):
            errors.append(f"{word_id}: weight is not a number")
        elif not 0.0 <= float(weight) <= 1.0:
            errors.append(f"{word_id}: weight {weight} outside 0..1")
    return errors


def build_links(
    lexicon: Mapping[str, Any], skills_by_item: Mapping[str, Sequence[str]]
) -> dict[str, Any]:
    """Build links from an explicit lexicon document (test helper)."""
    wordlist: dict[str, Any] = {"entries": []}
    for word in lexicon.get("entries", []):
        for item in word.get("items", []):
            wordlist["entries"].append(
                {"id": item, "hanzi": "", "skills": list(skills_by_item.get(item, []))}
            )
    return _links_document(lexicon.get("entries", []), wordlist)


def build_diagnostic(coverage: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """Build a diagnostic set from explicit layer values (test helper)."""
    items = [
        {
            "item_id": f"w{index:04d}",
            "hanzi": value,
            "covers": [f"{layer}:{value}"],
            "source": "test",
        }
        for index, (layer, values) in enumerate(coverage.items(), start=1)
        for value in values
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/lexicon.py",
        "items": items,
        "coverage": {layer: list(values) for layer, values in coverage.items()},
        "missing": {layer: [] for layer, values in coverage.items() if not values},
    }


def validate_diagnostic(document: Mapping[str, Any]) -> list[str]:
    """A diagnostic set is only useful when all six layers have entries."""
    errors: list[str] = []
    for layer in COVERAGE_LAYERS:
        if not document.get("coverage", {}).get(layer):
            errors.append(f"{layer}: no diagnostic item")
        if document.get("missing", {}).get(layer):
            errors.append(f"{layer}: missing {document['missing'][layer]}")
    return errors


REPORT_BEGIN = "<!-- lexicon-quota:begin -->"
REPORT_END = "<!-- lexicon-quota:end -->"


def annotate_report(document: Mapping[str, Any], path: Path = COVERAGE_REPORT) -> bool:
    """Write the teaching-lexicon quota into the coverage report.

    The report is generated evidence in the private workspace; this adds
    (or replaces) a clearly delimited section so the quota rules and
    their gaps are visible where the spec requires them.
    """
    if not path.exists():
        return False
    summary = document["summary"]
    quota = summary["quota"]
    lines = [
        REPORT_BEGIN,
        "",
        "## 教学词表配额（P14）",
        "",
        f"> 由 `scripts/lexicon.py` 追加；教学词 {summary['total']} 条，"
        f"单音节 {summary['mono_syllable']} 条，读音条目 {summary['items_resolved']} 个。",
        "",
        "| 目标 | 配额 | 实际 | 说明 |",
        "|---|---|---|---|",
    ]
    notes = {
        "high_frequency": "词频源未定，frequency_rank 一律 null",
        "scenario": "按六个场景选的词",
        "phonological": "读音全部由覆盖条目承载的词",
    }
    for key in QUOTA_KEYS:
        lines.append(
            f"| {key} | ≥{quota['targets'][key]}% | {quota['percent'][key]}% "
            f"({quota['counts'][key]}) | {notes[key]} |"
        )
    lines.extend(["", "**缺口**", ""])
    if summary["gaps"]:
        for gap in summary["gaps"]:
            lines.append(
                f"- `{gap['quota']}`：目标 ≥{gap['target']}%，实际 {gap['actual']}%。"
                f"原因：{gap['reason']}补法：{gap['remedy']}"
            )
    else:
        lines.append("- 无。")
    lines.extend(["", REPORT_END, ""])
    block = "\n".join(lines)
    text = path.read_text(encoding="utf-8")
    if REPORT_BEGIN in text and REPORT_END in text:
        head, _, rest = text.partition(REPORT_BEGIN)
        _, _, tail = rest.partition(REPORT_END)
        text = head + block + tail.lstrip("\n")
    else:
        text = text.rstrip("\n") + "\n\n" + block
    path.write_text(text, encoding="utf-8")
    return True


def write(document: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(dict(document), allow_unicode=True, sort_keys=True), encoding="utf-8"
    )


def load_wordlist(path: Path = WORDLIST) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def build_from_reference() -> dict[str, Any]:
    """Read the pinned snapshot, resolve the curated words and build."""
    reference = Path(os.environ["POLYLECT_REF"]) if os.environ.get("POLYLECT_REF") else None
    ngli_path, _ = locate(SOURCES_BY_ID["ngli"], reference=reference)
    guangyun_path, _ = locate(SOURCES_BY_ID["guangyun"], reference=reference)
    qieyun_path, _ = locate(SOURCES_BY_ID["qieyun_zaonhe"], reference=reference)
    dictionary = parse_ngli(ngli_path)
    readings, _ = parse_guangyun(guangyun_path)
    tones = tone_lookup(readings)
    single_spellings: dict[str, list[str]] = {}
    compound_spellings: dict[str, list[str]] = {}
    for entry in dictionary.singles:
        single_spellings.setdefault(entry.hanzi, []).append(entry.spelling)
    for entry in dictionary.compounds:
        compound_spellings.setdefault(entry.hanzi, []).append(entry.spelling)
    teaching, _ = resolve_words(
        compounds=compound_spellings,
        single_spellings=single_spellings,
        tone8=tones,
        qieyun5=load_qieyun5(qieyun_path),
    )
    wordlist = load_wordlist()
    return build({"wordlist": wordlist, "teaching": teaching})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--lexicon", type=Path, default=LEXICON)
    parser.add_argument("--diagnostic", type=Path, default=DIAGNOSTIC)
    parser.add_argument("--links", type=Path, default=LINKS)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST)
    parser.add_argument("--skills", type=Path, default=SKILLS)
    parser.add_argument("--report", type=Path, default=COVERAGE_REPORT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        document = build_from_reference()
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    wordlist = load_wordlist(args.wordlist)
    item_ids = {str(entry.get("id")) for entry in wordlist.get("entries", [])}
    errors = validate(document, item_ids)
    errors.extend(validate_diagnostic(document["diagnostic_set"]))
    skill_doc = yaml.safe_load(args.skills.read_text(encoding="utf-8"))
    skill_ids = {str(skill.get("id")) for skill in skill_doc.get("skills", [])}
    word_ids = {entry["word_id"] for entry in document["entries"]}
    errors.extend(validate_links(document["links"], word_ids, skill_ids))
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.check:
        print(
            f"ok: {len(document['entries'])} teaching words, "
            f"{len(document['links']['links'])} links, "
            f"{len(document['diagnostic_set']['items'])} diagnostic items"
        )
        return 0
    write(document, args.lexicon)
    write(document["diagnostic_set"], args.diagnostic)
    write(document["links"], args.links)
    annotate_report(document, args.report)
    print(f"ok: wrote {args.lexicon}, {args.diagnostic} and {args.links}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
