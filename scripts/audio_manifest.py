"""Build the audio manifest, including the honest 0.0.0 fallback (P16).

PR24 / PS10 / D48:

* 0.0.0 ships synthesised tone sweeps only; segmental HVPT is optional.
* 0.0.1's content target is at least five speakers of segmental audio.
  That is a project goal, not a law of nature, and this module never
  claims it when the recordings do not exist.
* Every asset records ``speaker_id``, ``license``, ``consent`` and
  ``source``. Assets without a licence or consent stay out of HVPT.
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


def build_synthetic(item_ids: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Build the 0.0.0 manifest: one tone sweep per surface tone.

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
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/audio_manifest.py",
        "assets": assets,
        "summary": {
            "speakers": 1,
            "demo_items": 0,
            "hvpt_items": 0,
            "tone_sweeps": len(assets),
            "waivers": [
                {
                    "asset": "hvpt",
                    "reason": (
                        "0.0.0 没有真人音段素材：主数据集不可下载（WenetSpeech-Wu），"
                        "YuBao 需登录，自录尚未进行。仅用合成调型哨。"
                    ),
                    "effect": "音段对立与 HVPT 标记为「音段未测」，不阻塞调型闭环。",
                    "remedy": (
                        "按 D48 自录或社区录音，每段记录许可与同意书；"
                        "达到 5 个说话人后由 audio_manifest.py --check 放行。"
                    ),
                }
            ],
        },
    }


def build(assets: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Wrap an explicit asset list (used by tests and future real audio)."""
    ids = [str(asset.get("id", "")) for asset in assets]
    if len(ids) != len(set(ids)):
        raise AudioError("duplicate asset ids")
    speakers = sorted({str(asset.get("speaker_id")) for asset in assets if asset.get("speaker_id")})
    hvpt = [asset for asset in assets if asset.get("kind") == "hvpt"]
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "scripts/audio_manifest.py",
        "assets": list(assets),
        "summary": {
            "speakers": len(speakers),
            "demo_items": sum(1 for asset in assets if asset.get("kind") == "demo"),
            "hvpt_items": len(hvpt),
            "tone_sweeps": sum(1 for asset in assets if asset.get("kind") == "tone_sweep"),
            "waivers": [],
        },
    }


def _check_asset(asset: dict[str, Any], item_ids: set[str]) -> list[str]:
    errors: list[str] = []
    asset_id = str(asset.get("id", ""))
    kind = asset.get("kind")
    if kind not in KINDS:
        errors.append(f"{asset_id}: kind {kind!r} is not one of {', '.join(KINDS)}")
    if str(asset.get("item_id", "")) not in item_ids:
        errors.append(f"{asset_id}: item_id {asset.get('item_id')!r} does not resolve")
    if kind == "hvpt":
        if not asset.get("license"):
            errors.append(f"{asset_id}: hvpt asset has no license")
        if not asset.get("consent"):
            errors.append(f"{asset_id}: hvpt asset has no consent")
        if not asset.get("speaker_id"):
            errors.append(f"{asset_id}: hvpt asset has no speaker_id")
    return errors


def validate(document: dict[str, Any], item_ids: set[str]) -> list[str]:
    """Return manifest contract violations (empty means valid)."""
    assets = document.get("assets", [])
    errors: list[str] = []
    ids = [str(asset.get("id", "")) for asset in assets]
    if len(ids) != len(set(ids)):
        errors.append("duplicate asset ids")
    for asset in assets:
        errors.extend(_check_asset(asset, item_ids))
    hvpt = [asset for asset in assets if asset.get("kind") == "hvpt"]
    speakers = {str(asset.get("speaker_id")) for asset in hvpt}
    if hvpt and len(speakers) < HVPT_MIN_SPEAKERS:
        errors.append(
            f"hvpt has {len(speakers)} speakers; the 0.0.1 content target is "
            f"at least {HVPT_MIN_SPEAKERS}"
        )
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
        document = build_synthetic(items)
    except (OSError, AudioError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    errors = validate(document, {item_id for item_id, _tone in items})
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.check:
        print(
            f"ok: {len(document['assets'])} assets "
            f"({document['summary']['tone_sweeps']} tone sweeps), "
            f"hvpt {document['summary']['hvpt_items']} speakers"
        )
        return 0
    write(document, args.out)
    print(f"ok: wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
