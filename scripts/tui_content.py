"""Export the practice content the TUI and Android app consume.

Both apps are GPL-3.0 app code; they may embed GPL content. To keep the
apps free of a YAML parser, the script exports the generated YAML into
two plain TSV files for each app:

    app-tui/data/content.tsv                        one row per practice item
    app-tui/data/tone_templates.tsv                 tone template medians
    app-android/app/src/main/assets/content.tsv     same content for Android
    app-android/app/src/main/assets/tone_templates.tsv

The content rows come from `wordlist.yaml` (readings) filtered to items
that belong to a scenario, so every practice target is a real word from
the shipped lexicon. The apps never invent readings.

Run from the repository root:

    python3 scripts/tui_content.py
    python3 scripts/tui_content.py --check
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "packs" / "shanghainese" / "data"
TUI_OUTPUT = ROOT / "app-tui" / "data"
ANDROID_OUTPUT = ROOT / "app-android" / "app" / "src" / "main" / "assets"
HEADER = "id\thanzit\troman\tgloss\ttone5\tunits\ttemplate\tskills\tscenario"


def load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def scenario_index(lexicon: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in lexicon.get("entries", []):
        for word_id in entry.get("items", []):
            scenario = (entry.get("scenarios") or [""])[0]
            if scenario and word_id not in out:
                out[str(word_id)] = str(scenario)
    return out


def item_rows(wordlist: dict[str, Any], lexicon: dict[str, Any]) -> list[list[str]]:
    scenarios = scenario_index(lexicon)
    rows: list[list[str]] = []
    for entry in wordlist.get("entries", []):
        word_id = str(entry["id"])
        if word_id not in scenarios:
            continue
        if entry.get("origin") == "teaching" and not entry.get("word_ids"):
            continue
        span = entry.get("span", {})
        template = str(span.get("template_id", ""))
        units = int(span.get("range", [0, 0])[1]) - int(span.get("range", [0, 0])[0])
        if units <= 0 or not template:
            continue
        skills = ",".join(str(skill) for skill in entry.get("skills", []))
        rows.append(
            [
                word_id,
                str(entry.get("hanzi_trad") or entry.get("hanzi") or ""),
                str(entry.get("roman", {}).get("text", "")),
                str(entry.get("gloss") or ""),
                str(entry.get("tone5") or ""),
                str(units),
                template,
                skills,
                scenarios[word_id],
            ]
        )
    rows.sort(key=lambda row: row[0])
    return rows


def template_rows(templates: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for template in templates.get("templates", []):
        median = [float(value) for value in template["median"]]
        units = int(template["n"])
        if len(median) != units * 2:
            raise SystemExit(f"{template['id']}: median has {len(median)} points")
        rows.append(
            [
                str(template["id"]),
                str(units),
                ",".join(f"{value:.6f}" for value in median),
            ]
        )
    return rows


def render(rows: list[list[str]], header: str = "") -> str:
    lines = []
    if header:
        lines.append(header)
    lines.extend("\t".join(row) for row in rows)
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, action="append", default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    outputs = args.out if args.out else [TUI_OUTPUT, ANDROID_OUTPUT]
    wordlist = load(DATA / "wordlist.yaml")
    lexicon = load(DATA / "lexicon.yaml")
    templates = load(DATA / "templates.yaml")
    content = render(item_rows(wordlist, lexicon), HEADER)
    template_text = render(template_rows(templates))
    failed = False
    for output in outputs:
        for name, text in (
            ("content.tsv", content),
            ("tone_templates.tsv", template_text),
        ):
            path = output / name
            if args.check:
                if not path.exists() or path.read_text(encoding="utf-8") != text:
                    print(f"error: {path} is stale; run scripts/tui_content.py")
                    failed = True
            else:
                output.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                print(f"wrote {path.relative_to(ROOT)} ({len(text.splitlines())} lines)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
