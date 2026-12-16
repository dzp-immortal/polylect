"""Curate a local WenetSpeech-Wu subset into the audio manifest (D78 / T36).

The main ~8,000-hour WenetSpeech-Wu corpus stays outside both git
repositories.  This script consumes a small canonical index (JSONL or
TSV) exported from the corpus metadata plus a local audio directory,
filters it to Shanghai Wu, maps transcripts to word-list items, enforces
speaker-disjoint train/dev/test splits and writes licensed ``demo`` /
``hvpt`` assets into the pack's ``audio/`` directory.

The hard gates are deliberate:

* an explicit licence, licence evidence and consent basis are required;
* all assets require ``--redistributable`` before any audio is copied;
* speakers are hashed in the manifest, and one speaker may appear in only
  one split;
* HVPT items need at least ``--min-speakers`` distinct speakers (default 5);
* only selected clips are copied; the 8,000-hour corpus is never imported
  into the repository or bundled wholesale.

Run from the repository root:

    python3 scripts/wenet_corpus.py \
        --index /path/to/wenet-wu-export.jsonl \
        --audio-root /path/to/wenet-wu-audio \
        --license "..." \
        --license-evidence /path/to/licence.pdf \
        --consent-basis "..." \
        --redistributable

The index rows need:
    utt_id, audio, speaker_id, variety, split, plus text or item_id.
Optional fields: duration_ms, consent (false rows are skipped).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sys
import wave
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

try:
    from scripts import audio_manifest
except ModuleNotFoundError:  # direct execution: python3 scripts/wenet_corpus.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import audio_manifest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "packs" / "shanghainese" / "data"
WORDLIST = DATA / "wordlist.yaml"
MANIFEST = DATA / "audio-manifest.yaml"
AUDIO_OUT = DATA / "audio"
CORPUS_NAME = "WenetSpeech-Wu"
DEFAULT_VARIETIES = ("上海", "上海话", "上海市区", "shanghai", "shanghainese")
SPLITS = ("train", "dev", "test")
MIN_SPEAKERS = 5
MIN_DURATION_MS = 100
MAX_DURATION_MS = 10_000
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class CorpusError(ValueError):
    """Raised when the corpus index cannot be curated safely."""


@dataclass(frozen=True)
class CorpusEntry:
    """One row from the canonical corpus index."""

    utt_id: str
    audio: str
    speaker: str
    variety: str
    split: str
    text: str
    item_id: str | None
    duration_ms: int | None
    consent: bool | None


@dataclass(frozen=True)
class Words:
    """Word-list index used to map corpus transcripts to item ids."""

    by_id: dict[str, dict[str, Any]]
    by_text: dict[str, str]


@dataclass(frozen=True)
class Selected:
    """One selected utterance and its resolved item/kind."""

    entry: CorpusEntry
    item_id: str
    kind: str


def _normalize_text(value: str) -> str:
    return "".join(value.split())


def load_words(wordlist: Path = WORDLIST) -> Words:
    """Load ``wordlist.yaml`` and build a unique transcript index."""
    document = yaml.safe_load(wordlist.read_text(encoding="utf-8"))
    entries = document.get("entries", []) if isinstance(document, dict) else []
    by_id: dict[str, dict[str, Any]] = {}
    candidates: dict[str, set[str]] = defaultdict(set)
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        item_id = str(entry["id"])
        by_id[item_id] = entry
        candidates[item_id].add(item_id)
        for field in ("hanzi", "hanzi_trad"):
            text = _normalize_text(str(entry.get(field) or ""))
            if text:
                candidates[text].add(item_id)
    by_text = {
        text: next(iter(ids))
        for text, ids in candidates.items()
        if len(ids) == 1
    }
    return Words(by_id=by_id, by_text=by_text)


def _parse_consent(value: Any, line: str) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in {"true", "1", "yes", "y"}:
        return True
    if lowered in {"false", "0", "no", "n"}:
        return False
    raise CorpusError(f"{line}: consent is not boolean: {value!r}")


def _parse_int(value: Any, field: str, line: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise CorpusError(f"{line}: {field} is not an integer: {value!r}") from error
    if number <= 0:
        raise CorpusError(f"{line}: {field} must be positive")
    return number


def _row_to_entry(row: dict[str, Any], line: str) -> CorpusEntry:
    utt_id = str(row.get("utt_id") or "").strip()
    audio = str(row.get("audio") or "").strip()
    speaker = str(row.get("speaker_id") or "").strip()
    variety = str(row.get("variety") or "").strip()
    split = str(row.get("split") or "").strip().lower()
    text = str(row.get("text") or row.get("transcript") or "").strip()
    item_id = str(row.get("item_id") or "").strip() or None
    if not utt_id or not audio or not speaker or not variety or not split:
        raise CorpusError(
            f"{line}: utt_id, audio, speaker_id, variety and split are required"
        )
    if split not in SPLITS:
        raise CorpusError(f"{line}: split {split!r} is not one of {', '.join(SPLITS)}")
    if not text and not item_id:
        raise CorpusError(f"{line}: need text or item_id")
    return CorpusEntry(
        utt_id=utt_id,
        audio=audio,
        speaker=speaker,
        variety=variety,
        split=split,
        text=text,
        item_id=item_id,
        duration_ms=_parse_int(row.get("duration_ms"), "duration_ms", line),
        consent=_parse_consent(row.get("consent"), line),
    )


def parse_index(path: Path) -> list[CorpusEntry]:
    """Parse a JSONL or TSV canonical index."""
    entries: list[CorpusEntry] = []
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        with path.open(encoding="utf-8") as handle:
            for number, raw in enumerate(handle, 1):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError as error:
                    raise CorpusError(f"line {number}: invalid JSON: {error}") from error
                if not isinstance(row, dict):
                    raise CorpusError(f"line {number}: row is not an object")
                entries.append(_row_to_entry(row, f"line {number}"))
    else:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            if reader.fieldnames is None:
                raise CorpusError("TSV index has no header")
            for number, row in enumerate(reader, 2):
                entries.append(_row_to_entry(dict(row), f"line {number}"))
    if not entries:
        raise CorpusError("corpus index is empty")
    return entries


def anonymize_speaker(raw: str) -> str:
    """Return a stable, non-reversible speaker id for the manifest."""
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"wsw-{digest}"


def validate_splits(entries: Sequence[CorpusEntry]) -> None:
    """Reject any speaker that appears in more than one split."""
    splits: dict[str, set[str]] = defaultdict(set)
    for entry in entries:
        splits[entry.speaker].add(entry.split)
    for speaker, values in splits.items():
        if len(values) > 1:
            raise CorpusError(
                f"speaker {speaker} appears in multiple splits: {', '.join(sorted(values))}"
            )


def _resolve_item(entry: CorpusEntry, words: Words) -> str | None:
    if entry.item_id:
        return entry.item_id if entry.item_id in words.by_id else None
    normalized = _normalize_text(entry.text)
    return words.by_text.get(normalized) or words.by_text.get(entry.text.strip())


def select_entries(  # noqa: PLR0913, PLR0917
    entries: Sequence[CorpusEntry],
    words: Words,
    varieties: Sequence[str] = DEFAULT_VARIETIES,
    min_speakers: int = MIN_SPEAKERS,
    max_speakers: int = MIN_SPEAKERS,
    allow_demo: bool = False,
) -> list[Selected]:
    """Filter to Shanghai Wu and select speaker-diverse per-item clips."""
    if min_speakers < 1 or max_speakers < min_speakers:
        raise CorpusError("need 1 <= min_speakers <= max_speakers")
    allowed = {value.strip().lower() for value in varieties}
    validate_splits(entries)
    groups: dict[str, dict[str, list[CorpusEntry]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for entry in entries:
        if entry.consent is False:
            continue
        if entry.variety.strip().lower() not in allowed:
            continue
        if entry.duration_ms is not None and not (
            MIN_DURATION_MS <= entry.duration_ms <= MAX_DURATION_MS
        ):
            continue
        item_id = _resolve_item(entry, words)
        if item_id is None:
            continue
        groups[item_id][entry.speaker].append(entry)
    selected: list[Selected] = []
    for item_id in sorted(groups):
        speakers = sorted(groups[item_id], key=anonymize_speaker)
        chosen = []
        for speaker in speakers[:max_speakers]:
            chosen.append(sorted(groups[item_id][speaker], key=lambda item: item.utt_id)[0])
        if len(chosen) >= min_speakers:
            selected.extend(Selected(entry, item_id, "hvpt") for entry in chosen)
        elif allow_demo and chosen:
            selected.extend(Selected(entry, item_id, "demo") for entry in chosen)
    if not selected:
        raise CorpusError(
            f"no Shanghai item reached {min_speakers} speakers; "
            "supply more speakers or use --allow-demo"
        )
    return selected


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _wav_duration_ms(path: Path) -> int | None:
    if path.suffix.lower() != ".wav":
        return None
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate()
    except (wave.Error, EOFError, OSError):
        return None
    if rate <= 0:
        return None
    return max(1, round(frames * 1000 / rate))


def _safe_part(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    return cleaned or "clip"


def _resolve_audio(audio_root: Path, raw: str) -> Path:
    candidate = Path(raw)
    path = candidate if candidate.is_absolute() else audio_root / candidate
    if not path.is_file():
        raise CorpusError(f"audio file not found: {path}")
    return path


def build_corpus_assets(  # noqa: PLR0913, PLR0917
    selected: Sequence[Selected],
    words: Words,
    audio_root: Path,
    audio_out: Path,
    manifest_path: Path,
    *,
    license_name: str,
    license_evidence: str,
    consent_basis: str,
) -> list[dict[str, Any]]:
    """Copy selected clips and build manifest asset records.

    Callers must have already checked ``--redistributable``.
    """
    audio_out.mkdir(parents=True, exist_ok=True)
    assets: list[dict[str, Any]] = []
    for item in selected:
        entry = item.entry
        source = _resolve_audio(audio_root, entry.audio)
        digest = _sha256_file(source)
        duration = entry.duration_ms or _wav_duration_ms(source)
        if duration is None:
            raise CorpusError(
                f"{entry.utt_id}: no duration_ms and cannot read WAV duration"
            )
        if not (MIN_DURATION_MS <= duration <= MAX_DURATION_MS):
            continue
        speaker_id = anonymize_speaker(entry.speaker)
        utt_tag = hashlib.sha256(entry.utt_id.encode("utf-8")).hexdigest()[:8]
        suffix = source.suffix.lower() or ".wav"
        filename = f"{_safe_part(item.item_id)}-{speaker_id}-{utt_tag}{suffix}"
        destination = audio_out / filename
        if destination.exists() and _sha256_file(destination) != digest:
            raise CorpusError(f"destination exists with different bytes: {destination}")
        if not destination.exists():
            shutil.copyfile(source, destination)
        relative = os.path.relpath(destination, manifest_path.parent).replace(os.sep, "/")
        word = words.by_id[item.item_id]
        assets.append(
            {
                "id": f"aud-{item.item_id}-{item.kind}-{speaker_id}-{utt_tag}",
                "kind": item.kind,
                "item_id": item.item_id,
                "speaker_id": speaker_id,
                "file": relative,
                "license": license_name,
                "license_evidence": license_evidence,
                "consent": True,
                "consent_basis": consent_basis,
                "source": audio_manifest.CORPUS_SOURCE,
                "corpus": CORPUS_NAME,
                "source_id": entry.utt_id,
                "variety": entry.variety,
                "split": entry.split,
                "sha256": digest,
                "duration_ms": duration,
                "tone5": str(word.get("tone5") or ""),
            }
        )
    if not assets:
        raise CorpusError("no selected clip survived duration checks")
    return assets


def build_document(  # noqa: PLR0913, PLR0917
    index_path: Path,
    audio_root: Path,
    wordlist_path: Path,
    manifest_path: Path,
    audio_out: Path,
    *,
    license_name: str,
    license_evidence: str,
    consent_basis: str,
    varieties: Sequence[str],
    min_speakers: int,
    max_speakers: int,
    allow_demo: bool,
) -> dict[str, Any]:
    """Build a complete manifest with curated corpus assets and tone sweeps."""
    if not license_name.strip() or not license_evidence.strip() or not consent_basis.strip():
        raise CorpusError("--license, --license-evidence and --consent-basis are required")
    if not index_path.is_file():
        raise CorpusError(f"corpus index not found: {index_path}")
    words = load_words(wordlist_path)
    entries = parse_index(index_path)
    selected = select_entries(
        entries,
        words,
        varieties=varieties,
        min_speakers=min_speakers,
        max_speakers=max_speakers,
        allow_demo=allow_demo,
    )
    corpus_assets = build_corpus_assets(
        selected,
        words,
        audio_root,
        audio_out,
        manifest_path,
        license_name=license_name,
        license_evidence=license_evidence,
        consent_basis=consent_basis,
    )
    item_pairs = [
        (str(item["id"]), str(item.get("tone5") or ""))
        for item in words.by_id.values()
    ]
    synthetic = audio_manifest.build_synthetic(item_pairs)["assets"]
    index_digest = _sha256_file(index_path)
    metadata = {
        "name": CORPUS_NAME,
        "license": license_name,
        "license_evidence": license_evidence,
        "consent_basis": consent_basis,
        "index_sha256": index_digest,
        "varieties": sorted({value for value in varieties}),
        "min_hvpt_speakers": min_speakers,
        "redistributable": True,
        "native_spot_check_required": True,
    }
    document = audio_manifest.build([*synthetic, *corpus_assets], corpus=metadata)
    errors = audio_manifest.validate(document, set(words.by_id))
    if errors:
        raise CorpusError("; ".join(errors))
    return document


def verify_manifest(
    manifest_path: Path = MANIFEST,
    wordlist_path: Path = WORDLIST,
) -> list[str]:
    """Validate a manifest and check corpus files/hashes on disk."""
    if not manifest_path.is_file():
        return [f"manifest not found: {manifest_path}"]
    document = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        return ["manifest is not a mapping"]
    words = load_words(wordlist_path)
    errors = audio_manifest.validate(document, set(words.by_id))
    for asset in document.get("assets", []):
        if not isinstance(asset, dict):
            continue
        if str(asset.get("source")) != audio_manifest.CORPUS_SOURCE:
            continue
        audio = manifest_path.parent / str(asset.get("file") or "")
        if not audio.is_file():
            errors.append(f"{asset.get('id')}: audio file missing: {audio}")
            continue
        digest = str(asset.get("sha256") or "")
        if not SHA256_RE.match(digest) or _sha256_file(audio) != digest:
            errors.append(f"{asset.get('id')}: sha256 does not match {audio}")
    return errors


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--audio-root", type=Path)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--audio-out", type=Path, default=AUDIO_OUT)
    parser.add_argument("--license")
    parser.add_argument("--license-evidence")
    parser.add_argument("--consent-basis")
    parser.add_argument("--redistributable", action="store_true")
    parser.add_argument("--variety", action="append", default=None)
    parser.add_argument("--min-speakers", type=int, default=MIN_SPEAKERS)
    parser.add_argument("--max-speakers", type=int, default=MIN_SPEAKERS)
    parser.add_argument("--allow-demo", action="store_true")
    parser.add_argument("--check", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.check:
            errors = verify_manifest(args.manifest, args.wordlist)
            if errors:
                for message in errors:
                    print(f"error: {message}", file=sys.stderr)
                return 1
            print(f"ok: corpus manifest valid: {args.manifest}")
            return 0
        if args.index is None or args.audio_root is None:
            raise CorpusError("--index and --audio-root are required")
        if not args.redistributable:
            raise CorpusError(
                "--redistributable is required before copying corpus audio: "
                "verify the licence allows bundling in the GPL app"
            )
        if args.license is None or args.license_evidence is None or args.consent_basis is None:
            raise CorpusError("--license, --license-evidence and --consent-basis are required")
        varieties = tuple(args.variety) if args.variety else DEFAULT_VARIETIES
        document = build_document(
            args.index,
            args.audio_root,
            args.wordlist,
            args.manifest,
            args.audio_out,
            license_name=args.license,
            license_evidence=args.license_evidence,
            consent_basis=args.consent_basis,
            varieties=varieties,
            min_speakers=args.min_speakers,
            max_speakers=args.max_speakers,
            allow_demo=args.allow_demo,
        )
    except (OSError, CorpusError, yaml.YAMLError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    audio_manifest.write(document, args.manifest)
    summary = document["summary"]
    print(
        f"ok: wrote {args.manifest}: hvpt items {summary['hvpt_items']}, "
        f"human speakers {summary['human_speakers']}, "
        f"copied assets {summary['hvpt_items'] + summary['demo_items']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
