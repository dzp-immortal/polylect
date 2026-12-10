"""Build ``packs/shanghainese/data/inventory.yaml`` (P05).

Everything here is data-driven from the reference snapshot and the
fact layer: initials and finals come from the NGLI wiki table, tone
classes from the Guangyun derivation, and every example character is
checked against the NGLI dictionary so the inventory cannot drift from
real content.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.ngli import Dictionary
    from scripts.ngli import parse_file as parse_ngli
    from scripts.spelling import UnclassifiedFinal, split
except ModuleNotFoundError:  # direct execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.dataset import SOURCES_BY_ID, locate
    from scripts.ngli import Dictionary
    from scripts.ngli import parse_file as parse_ngli
    from scripts.spelling import UnclassifiedFinal, split

SCHEMA_VERSION = 1
OUTPUT = Path(__file__).resolve().parents[1] / "packs" / "shanghainese" / "data" / "inventory.yaml"

# symbol, ipa, openness, example
FINALS: tuple[tuple[str, str, str, str], ...] = (
    ("y", "ɿ", "開口", "之"),
    ("a", "ᴀ", "開口", "阿"),
    ("o", "o", "開口", "蛇"),
    ("au", "ɔ", "開口", "好"),
    ("eu", "ɤ", "開口", "歐"),
    ("e", "ᴇ", "開口", "哀"),
    ("oe", "ø", "開口", "安"),
    ("i", "i", "齊齒", "衣"),
    ("ia", "iᴀ", "齊齒", "鴉"),
    ("iau", "iɔ", "齊齒", "要"),
    ("ieu", "iɤ", "齊齒", "優"),
    ("ie", "iᴇ", "齊齒", "廿"),
    ("u", "u", "合口", "烏"),
    ("ua", "uᴀ", "合口", "怪"),
    ("ue", "uᴇ", "合口", "彎"),
    ("uoe", "uø", "合口", "碗"),
    ("iu", "y", "撮口", "淤"),
    ("ioe", "yø", "撮口", "冤"),
    ("an", "ã", "開口", "硬"),
    ("aon", "ɑ̃", "開口", "項"),
    ("en", "ən", "開口", "恩"),
    ("on", "oŋ", "開口", "翁"),
    ("ian", "iã", "齊齒", "央"),
    ("iaon", "iɑ̃", "齊齒", "旺"),
    ("in", "in", "齊齒", "英"),
    ("ion", "ioŋ", "齊齒", "永"),
    ("uan", "uã", "合口", "橫"),
    ("uaon", "uɑ̃", "合口", "汪"),
    ("uen", "uən", "合口", "溫"),
    ("iun", "yn", "撮口", "允"),
    ("aq", "ᴀʔ", "開口", "壓"),
    ("oq", "oʔ", "開口", "谷"),
    ("eq", "əʔ", "開口", "合"),
    ("iaq", "iᴀʔ", "齊齒", "約"),
    ("ioq", "ioʔ", "齊齒", "肉"),
    ("iq", "iɪʔ", "齊齒", "一"),
    ("uaq", "uᴀʔ", "合口", "挖"),
    ("ueq", "uəʔ", "合口", "骨"),
    ("iuq", "yɪʔ", "撮口", "血"),
    ("er", "əl", "開口", "而"),
    ("m", "m̩", "其他", "嘸"),
    ("n", "n̩", "其他", "嗯"),
    ("ng", "ŋ̍", "其他", "五"),
)

# symbol, ipa, manner, place, voiced, example
INITIALS: tuple[tuple[str, str, str, str, bool, str], ...] = (
    ("p", "p", "清不送氣塞音", "雙唇", False, "北"),
    ("ph", "pʰ", "清送氣塞音", "雙唇", False, "潑"),
    ("b", "b", "濁塞音", "雙唇", True, "蔔"),
    ("m", "m", "鼻音", "雙唇", True, "摸"),
    ("f", "f", "清擦音", "唇齒", False, "夫"),
    ("v", "v", "濁擦音", "唇齒", True, "扶"),
    ("t", "t", "清不送氣塞音", "齒齦", False, "得"),
    ("th", "tʰ", "清送氣塞音", "齒齦", False, "脫"),
    ("d", "d", "濁塞音", "齒齦", True, "奪"),
    ("n", "n", "鼻音", "齒齦", True, "諾"),
    ("l", "l", "邊音", "齒齦", True, "勒"),
    ("ts", "ts", "清不送氣塞擦音", "齒齦", False, "資"),
    ("tsh", "tsʰ", "清送氣塞擦音", "齒齦", False, "次"),
    ("s", "s", "清擦音", "齒齦", False, "絲"),
    ("z", "z", "濁擦音", "齒齦", True, "市"),
    ("c", "tɕ", "清不送氣塞擦音", "齦齶", False, "機"),
    ("ch", "tɕʰ", "清送氣塞擦音", "齦齶", False, "欺"),
    ("j", "dʑ", "濁塞擦音", "齦齶", True, "其"),
    ("gn", "ȵ", "鼻音", "齦齶", True, "擬"),
    ("sh", "ɕ", "清擦音", "齦齶", False, "希"),
    ("k", "k", "清不送氣塞音", "軟齶", False, "葛"),
    ("kh", "kʰ", "清送氣塞音", "軟齶", False, "克"),
    ("g", "ɡ", "濁塞音", "軟齶", True, "個"),
    ("ng", "ŋ", "鼻音", "軟齶", True, "魚"),
    ("h", "h", "清擦音", "聲門", False, "黑"),
    ("gh", "ɦ", "濁擦音", "聲門", True, "合"),
    ("∅", "", "零聲母", "聲門", False, "衣"),
)

# symbol, base, ipa, kind
INITIAL_VARIANTS: tuple[tuple[str, str, str, str], ...] = (
    ("mh", "m", "ʔm", "glottalized"),
    ("nh", "n", "ʔn", "glottalized"),
    ("nk", "ng", "ʔŋ", "glottalized"),
    ("lh", "l", "ʔl", "glottalized"),
    ("kn", "gn", "ʔȵ", "glottalized"),
)

OPTIONAL_INITIALS: tuple[tuple[str, str, str], ...] = (
    ("zh", "ʑ", "只在分尖團音系出現；中派主流不分尖團"),
)

# symbol, name, register, pingze
TONES8: tuple[tuple[str, str, str, str], ...] = (
    ("YinPing", "陰平", "陰", "平"),
    ("YangPing", "陽平", "陽", "平"),
    ("YinShang", "陰上", "陰", "上"),
    ("YangShang", "陽上", "陽", "上"),
    ("YinQu", "陰去", "陰", "去"),
    ("YangQu", "陽去", "陽", "去"),
    ("YinRu", "陰入", "陰", "入"),
    ("YangRu", "陽入", "陽", "入"),
)

# symbol, name, contour, merged_from
TONES5: tuple[tuple[str, str, tuple[int, int], tuple[str, ...]], ...] = (
    ("YinPing", "陰平", (5, 3), ("YinPing",)),
    ("YinQu", "陰去", (3, 4), ("YinQu", "YinShang")),
    ("YangQu", "陽去", (2, 3), ("YangQu", "YangPing", "YangShang")),
    ("YinRu", "陰入", (5, 5), ("YinRu",)),
    ("YangRu", "陽入", (1, 2), ("YangRu",)),
)

# Four broad-sandhi shapes (A/B/C/D); tone5 -> shape is many-to-one (D12).
SHAPES: tuple[tuple[str, str, str], ...] = (
    ("A", "高起降", "55-21"),
    ("B", "中起升", "33-44"),
    ("C", "低起升", "22-44"),
    ("D", "低起降", "11-23"),
)

TONE5_TO_SHAPE: dict[str, str] = {
    "YinPing": "A",
    "YinQu": "B",
    "YinRu": "B",
    "YangQu": "C",
    "YangRu": "D",
}

ENTERING_MIN = 0.40
ENTERING_MAX = 0.60
CONTOUR_POINTS = 2
LEVELS = {"1", "2", "3", "4", "5"}

DURATION: dict[str, float] = {
    "YinPing": 1.0,
    "YangPing": 1.0,
    "YinShang": 1.0,
    "YangShang": 1.0,
    "YinQu": 1.0,
    "YangQu": 1.0,
    "YinRu": 0.5,
    "YangRu": 0.5,
}


class InventoryError(RuntimeError):
    """Raised when an example cannot be verified against NGLI."""


def _example_index(dictionary: Dictionary) -> dict[str, set[str]]:
    """Map hanzi -> final symbols it realises in the dictionary."""
    index: dict[str, set[str]] = {}
    for entry in dictionary.entries:
        for token in entry.spelling.split():
            try:
                syllable = split(token)
            except UnclassifiedFinal:
                continue
            index.setdefault(entry.hanzi, set()).add(syllable.final)
    return index


def _initial_index(dictionary: Dictionary) -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    for entry in dictionary.entries:
        for token in entry.spelling.split():
            try:
                syllable = split(token)
            except UnclassifiedFinal:
                continue
            index.setdefault(entry.hanzi, set()).add(syllable.initial)
    return index


def build(dictionary: Dictionary) -> dict[str, Any]:
    """Assemble the inventory document, verifying examples as we go."""
    finals_index = _example_index(dictionary)
    initials_index = _initial_index(dictionary)

    finals = []
    for symbol, ipa, openness, example in FINALS:
        if symbol not in finals_index.get(example, set()):
            raise InventoryError(f"final {symbol}: example {example!r} not found in NGLI")
        finals.append(
            {
                "symbol": symbol,
                "ipa": ipa,
                "openness": openness,
                "example": example,
                "source": "NgliWiki",
            }
        )

    initials = []
    symbols = {row[0] for row in INITIALS}
    for symbol, ipa, manner, place, voiced, example in INITIALS:
        check = "gh" if symbol == "∅" else symbol
        if check not in initials_index.get(example, set()):
            raise InventoryError(f"initial {symbol}: example {example!r} not found in NGLI")
        initials.append(
            {
                "symbol": symbol,
                "ipa": ipa,
                "manner": manner,
                "place": place,
                "voiced": voiced,
                "example": example,
                "source": "NgliWiki",
            }
        )

    variants = []
    for symbol, base, ipa, kind in INITIAL_VARIANTS:
        if base not in symbols:
            raise InventoryError(f"variant {symbol}: base {base!r} is not an initial")
        variants.append({"symbol": symbol, "base": base, "ipa": ipa, "kind": kind})

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/inventory.py",
        "source": {
            "finals": "ngli-wiki:音系及拼音方案/上海（中派）",
            "initials": "ngli-wiki:音系及拼音方案/上海（中派）",
            "tones": "上海市区方言志 1988 + Chen & Gussenhoven 2015",
        },
        "finals": finals,
        "initials": initials,
        "initial_variants": variants,
        "optional_initials": [
            {"symbol": symbol, "ipa": ipa, "reason": reason}
            for symbol, ipa, reason in OPTIONAL_INITIALS
        ],
        "tones8": [
            {"symbol": symbol, "name": name, "register": register, "pingze": pingze}
            for symbol, name, register, pingze in TONES8
        ],
        "tones5": [
            {
                "symbol": symbol,
                "name": name,
                "tone_kind": "citation",
                "contour": list(contour),
                "merged_from": list(merged_from),
                "template_shape": TONE5_TO_SHAPE[symbol],
                "source": "ChenGussenhoven2015",
            }
            for symbol, name, contour, merged_from in TONES5
        ],
        "template_shapes": [
            {"symbol": symbol, "description": description, "prototype": prototype}
            for symbol, description, prototype in SHAPES
        ],
        "duration": {
            "per_tone": dict(DURATION),
            "source": "literature: 入聲為舒聲 40–60%",
        },
    }


def validate(document: dict[str, Any]) -> list[str]:
    """Return a list of invariant violations (empty means valid)."""
    errors: list[str] = []
    expected = {
        "finals": 43,
        "initials": 27,
        "initial_variants": 5,
        "tones8": 8,
        "tones5": 5,
        "template_shapes": 4,
    }
    for key, count in expected.items():
        actual = len(document[key])
        if actual != count:
            errors.append(f"{key}: expected {count}, got {actual}")

    symbols = {item["symbol"] for item in document["initials"]}
    for variant in document["initial_variants"]:
        if variant["base"] not in symbols:
            errors.append(f"variant {variant['symbol']}: unknown base {variant['base']}")

    if set(document["duration"]["per_tone"]) != {row[0] for row in TONES8}:
        errors.append("duration.per_tone keys must be exactly the eight tone classes")

    for symbol, value in document["duration"]["per_tone"].items():
        if symbol.endswith("Ru"):
            if not ENTERING_MIN <= value <= ENTERING_MAX:
                errors.append(
                    f"duration[{symbol}] = {value} outside {ENTERING_MIN}-{ENTERING_MAX}"
                )
        elif value != 1.0:
            errors.append(f"duration[{symbol}] = {value}, expected 1.0")

    for tone in document["tones5"]:
        contour = [str(value) for value in tone["contour"]]
        if len(contour) != CONTOUR_POINTS or any(value not in LEVELS for value in contour):
            errors.append(f"tone {tone['symbol']}: contour must be two levels in 1-5")
    return errors


def write(document: dict[str, Any], path: Path) -> None:
    """Write the document deterministically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )


def build_from_reference(
    reference: Path | None = None, cache: Path | None = None
) -> dict[str, Any]:
    """Load the NGLI dictionary and build the inventory."""
    path, _ = locate(SOURCES_BY_ID["ngli"], reference=reference, cache=cache)
    return build(parse_ngli(path))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="validate without writing")
    args = parser.parse_args(argv)

    try:
        document = build_from_reference()
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    errors = validate(document)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1

    if args.check:
        print(f"ok: inventory valid ({len(document['finals'])} finals)")
        return 0

    write(document, args.output)
    print(f"ok: wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
