"""Build the audio manifest, including the honest fallback (P16 / D78).

PR24 / PS10 / D48 / D78:

* Without curated human audio the manifest ships synthesised tone
  sweeps only and explicitly records a waiver; it never claims HVPT
  when the recordings do not exist.
* When the WenetSpeech-Wu corpus is available, ``scripts/wenet_corpus.py``
  curates a licensed Shanghai subset into real ``demo``/``hvpt`` assets
  and merges them with these tone sweeps. See D78 for the premise.
* Every human asset records ``speaker_id``, ``license``, ``consent``
  and ``source``; corpus assets additionally record provenance, split
  and licence evidence. Assets without a licence or consent stay out
  of HVPT.
* TTS is never passed off as a human HVPT source; missing segmental
  audio is recorded as a waiver and the UI marks "音段未测" (HC-20).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
REPO = Path(__file__).resolve().parents[1]
OUTPUT = REPO / "packs" / "shanghainese" / "data" / "audio-manifest.yaml"
WORDLIST = REPO / "packs" / "shanghainese" / "data" / "wordlist.yaml"
KINDS = ("demo", "hvpt", "tone_sweep")
HVPT_MIN_SPEAKERS = 5
SYNTHETIC_SPEAKER = "synthetic"
SYNTHETIC_LICENSE = "GPL-3.0-only"
SYNTHETIC_SOURCE = "synthesised"
CORPUS_SOURCE = "wenetspeech-wu"
SPLITS = ("train", "dev", "test")
SHA256_HEX_LEN = 64
TONE5 = ("YinPing", "YinQu", "YangQu", "YinRu", "YangRu")
# Five-level contours from data/inventory.yaml; the sweep is generated
# from these, never recorded from a person.
TONE_CONTOURS = {
    "YinPing": [[5, 3]],
    "YinQu": [[3, 4]],
    "YangQu": [[2, 3]],
    "YinRu": [[5, 5]],
    "YangRu": [[1, 2]],
}


class AudioError(ValueError):
    """Raised when the manifest cannot be built."""


def _sweep_asset(item_id: str, tone5: str) -> dict[str, Any]:
    contour = TONE_CONTOURS[tone5]
    return {
        "id": f"aud-{item_id}-tone-{tone5}",
        "kind": "tone_sweep",
        "item_id": item_id,
        "speaker_id": SYNTHETIC_SPEAKER,
        "file": f"audio/{item_id}-tone-{tone5}.wav",
        "license": SYNTHETIC_LICENSE,
        "consent": True,
        "source": "synthesised",
        "sha256": None,
        "duration_ms": None,
        "tone5": tone5,
        "contour": contour,
    }


def _is_synthetic(asset: dict[str, Any]) -> bool:
    return str(asset.get("source")) == SYNTHETIC_SOURCE or str(
        asset.get("speaker_id")
    ) == SYNTHETIC_SPEAKER


def _human_speakers(assets: Sequence[dict[str, Any]]) -> list[str]:
    return sorted(
        {
            str(asset.get("speaker_id"))
            for asset in assets
            if not _is_synthetic(asset) and asset.get("speaker_id")
        }
    )


def summarize(assets: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Summarise human and synthetic assets separately (D78)."""
    human = _human_speakers(assets)
    return {
        "speakers": len(human),
        "human_speakers": len(human),
        "synthetic_assets": sum(1 for asset in assets if _is_synthetic(asset)),
        "demo_items": sum(1 for asset in assets if asset.get("kind") == "demo"),
        "hvpt_items": sum(1 for asset in assets if asset.get("kind") == "hvpt"),
        "tone_sweeps": sum(1 for asset in assets if asset.get("kind") == "tone_sweep"),
    }


def build(
    assets: Sequence[dict[str, Any]],
    waivers: Sequence[dict[str, Any]] | None = None,
    corpus: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wrap an explicit asset list (used by tests and real audio imports)."""
    ids = [str(asset.get("id", "")) for asset in assets]
    if len(ids) != len(set(ids)):
        raise AudioError("duplicate asset ids")
    summary = summarize(assets)
    summary["waivers"] = list(waivers or [])
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/audio_manifest.py",
        "assets": list(assets),
        "summary": summary,
    }
    if corpus is not None:
        document["corpus"] = dict(corpus)
    return document


def build_synthetic(item_ids: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Build the fallback manifest: one tone sweep per surface tone.

    A sweep is a generated pitch contour, so five assets cover the five
    tones; each names a real word-list item of that tone as its anchor.
    """
    assets: list[dict[str, Any]] = []
    by_tone: dict[str, str] = {}
    for item_id, tone5 in item_ids:
        by_tone.setdefault(tone5, item_id)
    for tone5 in TONE5:
        anchor = by_tone.get(tone5)
        if anchor is not None:
            assets.append(_sweep_asset(anchor, tone5))
    waiver = {
        "asset": "hvpt",
        "reason": (
            "当前快照尚未落地经许可核验与筛选的真人音段素材"
            "（WenetSpeech-Wu 主数据集接入见 D78/T36–T37）。仅用合成调型哨。"
        ),
        "effect": "音段对立与 HVPT 标记为「音段未测」，不阻塞调型闭环。",
        "remedy": (
            "取得 WenetSpeech-Wu 主数据集并保留许可证据后运行 "
            "scripts/wenet_corpus.py 生成经筛选的真人资产；"
            "达到每项至少 5 个说话人后由 audio_manifest.py --check 放行。"
        ),
    }
    return build(assets, waivers=[waiver])


def _check_asset(asset: dict[str, Any], item_ids: set[str]) -> list[str]:  # noqa: PLR0912
    errors: list[str] = []
    asset_id = str(asset.get("id", ""))
    kind = asset.get("kind")
    if kind not in KINDS:
        errors.append(f"{asset_id}: kind {kind!r} is not one of {', '.join(KINDS)}")
    if str(asset.get("item_id", "")) not in item_ids:
        errors.append(f"{asset_id}: item_id {asset.get('item_id')!r} does not resolve")
    if kind == "hvpt":
        if _is_synthetic(asset):
            errors.append(f"{asset_id}: hvpt asset cannot be synthetic")
        if not asset.get("license"):
            errors.append(f"{asset_id}: hvpt asset has no license")
        if not asset.get("consent"):
            errors.append(f"{asset_id}: hvpt asset has no consent")
        if not asset.get("speaker_id"):
            errors.append(f"{asset_id}: hvpt asset has no speaker_id")
    if str(asset.get("source")) == CORPUS_SOURCE:
        for field in ("license", "license_evidence", "speaker_id", "variety", "split", "file"):
            if not str(asset.get(field, "")).strip():
                errors.append(f"{asset_id}: corpus asset has no {field}")
        if asset.get("consent") is not True:
            errors.append(f"{asset_id}: corpus asset must have consent: true")
        if str(asset.get("split")) not in SPLITS:
            errors.append(f"{asset_id}: corpus split must be one of {', '.join(SPLITS)}")
        digest = str(asset.get("sha256", ""))
        if len(digest) != SHA256_HEX_LEN or any(
            char not in "0123456789abcdef" for char in digest
        ):
            errors.append(f"{asset_id}: corpus asset needs a lowercase sha256")
        if not isinstance(asset.get("duration_ms"), int) or int(asset.get("duration_ms", 0)) <= 0:
            errors.append(f"{asset_id}: corpus asset needs positive duration_ms")
    return errors


def validate(document: dict[str, Any], item_ids: set[str]) -> list[str]:
    """Return manifest contract violations (empty means valid)."""
    assets = document.get("assets", [])
    errors: list[str] = []
    ids = [str(asset.get("id", "")) for asset in assets]
    if len(ids) != len(set(ids)):
        errors.append("duplicate asset ids")
    speaker_splits: dict[str, set[str]] = {}
    for asset in assets:
        errors.extend(_check_asset(asset, item_ids))
        if str(asset.get("source")) == CORPUS_SOURCE and asset.get("speaker_id"):
            speaker_splits.setdefault(str(asset["speaker_id"]), set()).add(
                str(asset.get("split", ""))
            )
    for speaker, splits in speaker_splits.items():
        if len(splits) > 1:
            errors.append(
                f"speaker {speaker} appears in multiple splits: {', '.join(sorted(splits))}"
            )
    hvpt = [asset for asset in assets if asset.get("kind") == "hvpt"]
    speakers = _human_speakers(hvpt)
    if hvpt and len(speakers) < HVPT_MIN_SPEAKERS:
        errors.append(
            f"hvpt has {len(speakers)} speakers; the 0.0.1 content target is "
            f"at least {HVPT_MIN_SPEAKERS}"
        )
    by_item: dict[str, set[str]] = {}
    for asset in hvpt:
        by_item.setdefault(str(asset.get("item_id")), set()).add(
            str(asset.get("speaker_id"))
        )
    for item_id, item_speakers in sorted(by_item.items()):
        if len(item_speakers) < HVPT_MIN_SPEAKERS:
            errors.append(
                f"hvpt item {item_id} has {len(item_speakers)} speakers; "
                f"needs at least {HVPT_MIN_SPEAKERS}"
            )
    corpus = document.get("corpus")
    if isinstance(corpus, dict):
        for field in ("name", "license", "license_evidence", "consent_basis", "index_sha256"):
            if not str(corpus.get(field, "")).strip():
                errors.append(f"corpus metadata has no {field}")
    return errors


def write(document: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=True), encoding="utf-8"
    )


def _item_ids(wordlist: Path = WORDLIST) -> list[tuple[str, str]]:
    """Return ``(item_id, tone5)`` pairs from the word list."""
    document: dict[str, Any] = yaml.safe_load(wordlist.read_text(encoding="utf-8"))
    return [
        (str(entry.get("id")), str(entry.get("tone5")))
        for entry in document.get("entries", [])
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        items = _item_ids(args.wordlist)
        item_ids = {item_id for item_id, _tone in items}
        if args.check:
            if not args.out.is_file():
                raise AudioError(f"manifest not found: {args.out}")
            loaded = yaml.safe_load(args.out.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise AudioError(f"manifest is not a mapping: {args.out}")
            document = loaded
        else:
            document = build_synthetic(items)
    except (OSError, AudioError, yaml.YAMLError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    errors = validate(document, item_ids)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.check:
        print(
            f"ok: {len(document['assets'])} assets "
            f"({document['summary']['tone_sweeps']} tone sweeps), "
            f"hvpt items {document['summary']['hvpt_items']}, "
            f"human speakers {document['summary']['human_speakers']}"
        )
        return 0
    write(document, args.out)
    print(f"ok: wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
