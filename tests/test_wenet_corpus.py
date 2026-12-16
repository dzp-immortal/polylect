"""Tests for the WenetSpeech-Wu corpus curation pipeline (D78 / T36)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import wave
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from scripts import audio_manifest, curriculum, wenet_corpus

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "packs" / "shanghainese" / "data"
WORDLIST = DATA / "wordlist.yaml"
MANIFEST = DATA / "audio-manifest.yaml"

WORD = "w0001"
TEXT = "妗"
WAV_DURATION_MS = 500


def write_wav(path: Path, frames: int = 8000, rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames)


def index_rows(  # noqa: PLR0913
    speakers: int = 5,
    *,
    variety: str = "上海",
    split: str = "train",
    item_id: str | None = None,
    text: str = TEXT,
    consent: bool | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(speakers):
        row: dict[str, Any] = {
            "utt_id": f"utt-{index:02d}",
            "audio": f"s{index:02d}.wav",
            "speaker_id": f"spk-{index:02d}",
            "variety": variety,
            "split": split,
            "text": text,
            "duration_ms": 500,
        }
        if item_id is not None:
            row["item_id"] = item_id
        if consent is not None:
            row["consent"] = consent
        rows.append(row)
    return rows


def make_corpus(directory: Path, rows: list[dict[str, Any]], *, jsonl: bool = False) -> Path:
    audio_root = directory / "corpus"
    for index in range(len({row["speaker_id"] for row in rows})):
        write_wav(audio_root / f"s{index:02d}.wav")
    if jsonl:
        path = directory / "index.jsonl"
        path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )
        return path
    columns = ["utt_id", "audio", "speaker_id", "variety", "split", "text", "duration_ms"]
    if any("item_id" in row for row in rows):
        columns.append("item_id")
    if any("consent" in row for row in rows):
        columns.append("consent")
    lines = ["\t".join(columns)]
    for row in rows:
        lines.append(
            "\t".join(
                "" if row.get(column) is None else str(row.get(column, ""))
                for column in columns
            )
        )
    path = directory / "index.tsv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def corpus_args(index: Path, audio_root: Path, manifest: Path, audio_out: Path) -> list[str]:
    return [
        "--index",
        str(index),
        "--audio-root",
        str(audio_root),
        "--manifest",
        str(manifest),
        "--audio-out",
        str(audio_out),
        "--wordlist",
        str(WORDLIST),
        "--license",
        "CC-BY-4.0 (test fixture)",
        "--license-evidence",
        "tests/fixtures/wenet-license.txt",
        "--consent-basis",
        "dataset consent basis recorded for test",
        "--redistributable",
    ]


class IndexAndSelectionTest(unittest.TestCase):
    def test_words_resolve_unique_transcript(self) -> None:
        words = wenet_corpus.load_words(WORDLIST)
        self.assertIn(WORD, words.by_id)
        self.assertEqual(words.by_text.get(TEXT), WORD)

    def test_select_filters_to_shanghai_and_maps_transcript(self) -> None:
        entries = [
            wenet_corpus._row_to_entry(row, "line")  # noqa: SLF001
            for row in index_rows(5, text=TEXT)
        ]
        rows = index_rows(5, variety="温州")
        entries.extend(
            wenet_corpus._row_to_entry(row, "line")  # noqa: SLF001
            for row in rows
        )
        selected = wenet_corpus.select_entries(entries, wenet_corpus.load_words(WORDLIST))
        self.assertEqual(len(selected), 5)
        self.assertEqual({item.item_id for item in selected}, {WORD})
        self.assertEqual({item.kind for item in selected}, {"hvpt"})
        self.assertEqual({item.entry.variety for item in selected}, {"上海"})

    def test_select_requires_five_speakers_unless_allow_demo(self) -> None:
        entries = [
            wenet_corpus._row_to_entry(row, "line")  # noqa: SLF001
            for row in index_rows(4)
        ]
        words = wenet_corpus.load_words(WORDLIST)
        with self.assertRaises(wenet_corpus.CorpusError):
            wenet_corpus.select_entries(entries, words)
        selected = wenet_corpus.select_entries(entries, words, allow_demo=True)
        self.assertEqual({item.kind for item in selected}, {"demo"})

    def test_select_trusts_explicit_item_id(self) -> None:
        entries = [
            wenet_corpus._row_to_entry(row, "line")  # noqa: SLF001
            for row in index_rows(5, item_id="w0003", text="茶")
        ]
        selected = wenet_corpus.select_entries(entries, wenet_corpus.load_words(WORDLIST))
        self.assertEqual({item.item_id for item in selected}, {"w0003"})

    def test_split_must_be_speaker_disjoint(self) -> None:
        rows = index_rows(5)
        split_row = dict(rows[0])
        split_row["utt_id"] = "utt-split-conflict"
        split_row["split"] = "test"
        rows.append(split_row)
        entries = [
            wenet_corpus._row_to_entry(row, "line")  # noqa: SLF001
            for row in rows
        ]
        with self.assertRaises(wenet_corpus.CorpusError):
            wenet_corpus.validate_splits(entries)

    def test_consent_false_rows_are_skipped(self) -> None:
        rows = index_rows(5, consent=False)
        entries = [
            wenet_corpus._row_to_entry(row, "line")  # noqa: SLF001
            for row in rows
        ]
        with self.assertRaises(wenet_corpus.CorpusError):
            wenet_corpus.select_entries(entries, wenet_corpus.load_words(WORDLIST))

    def test_jsonl_index_parses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            path = make_corpus(directory, index_rows(5), jsonl=True)
            entries = wenet_corpus.parse_index(path)
            self.assertEqual(len(entries), 5)
            self.assertEqual(entries[0].text, TEXT)


class ManifestBuildTest(unittest.TestCase):
    def test_cli_builds_valid_manifest_and_copies_only_selected_audio(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            index = make_corpus(directory, index_rows(5))
            manifest = directory / "data" / "audio-manifest.yaml"
            audio_out = directory / "data" / "audio"
            extra = directory / "corpus" / "unused.wav"
            write_wav(extra)
            code = wenet_corpus.main(corpus_args(index, directory / "corpus", manifest, audio_out))
            self.assertEqual(code, 0)
            document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
            self.assertEqual(document["summary"]["human_speakers"], 5)
            self.assertEqual(document["summary"]["hvpt_items"], 5)
            self.assertEqual(document["summary"]["tone_sweeps"], 5)
            self.assertEqual(document["summary"]["waivers"], [])
            self.assertEqual(document["corpus"]["name"], "WenetSpeech-Wu")
            self.assertTrue(document["corpus"]["native_spot_check_required"])
            assets = [
                asset
                for asset in document["assets"]
                if asset["source"] == "wenetspeech-wu"
            ]
            self.assertEqual(len(assets), 5)
            self.assertEqual({asset["kind"] for asset in assets}, {"hvpt"})
            self.assertEqual({asset["split"] for asset in assets}, {"train"})
            self.assertTrue(all(asset["speaker_id"].startswith("wsw-") for asset in assets))
            self.assertTrue(all(asset["tone5"] == "YinPing" for asset in assets))
            copied = sorted(audio_out.glob("*.wav"))
            self.assertEqual(len(copied), 5)
            for asset in assets:
                path = manifest.parent / asset["file"]
                self.assertTrue(path.is_file(), path)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(asset["sha256"], digest)
            self.assertEqual(wenet_corpus.verify_manifest(manifest, WORDLIST), [])
            item_ids = set(wenet_corpus.load_words(WORDLIST).by_id)
            self.assertEqual(audio_manifest.validate(document, item_ids), [])

    def test_cli_requires_redistributable_flag(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            index = make_corpus(directory, index_rows(5))
            manifest = directory / "audio-manifest.yaml"
            audio_out = directory / "audio"
            args = corpus_args(index, directory / "corpus", manifest, audio_out)
            args.remove("--redistributable")
            self.assertEqual(wenet_corpus.main(args), 1)
            self.assertFalse(manifest.exists())
            self.assertFalse(audio_out.exists())

    def test_cli_requires_license_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            index = make_corpus(directory, index_rows(5))
            manifest = directory / "audio-manifest.yaml"
            audio_out = directory / "audio"
            args = corpus_args(index, directory / "corpus", manifest, audio_out)
            position = args.index("--license-evidence")
            del args[position : position + 2]
            self.assertEqual(wenet_corpus.main(args), 1)
            self.assertFalse(manifest.exists())

    def test_wav_duration_is_used_when_index_omits_it(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            rows = index_rows(5)
            for row in rows:
                row.pop("duration_ms")
            index = make_corpus(directory, rows)
            manifest = directory / "audio-manifest.yaml"
            audio_out = directory / "audio"
            self.assertEqual(
                wenet_corpus.main(corpus_args(index, directory / "corpus", manifest, audio_out)),
                0,
            )
            document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
            durations = [
                asset["duration_ms"]
                for asset in document["assets"]
                if asset["source"] == "wenetspeech-wu"
            ]
            self.assertTrue(durations)
            self.assertTrue(all(duration == WAV_DURATION_MS for duration in durations))

    def test_check_detects_tampered_copied_audio(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            index = make_corpus(directory, index_rows(5))
            manifest = directory / "audio-manifest.yaml"
            audio_out = directory / "audio"
            self.assertEqual(
                wenet_corpus.main(corpus_args(index, directory / "corpus", manifest, audio_out)),
                0,
            )
            self.assertEqual(wenet_corpus.verify_manifest(manifest, WORDLIST), [])
            target = next(audio_out.glob("*.wav"))
            target.write_bytes(b"tampered")
            errors = wenet_corpus.verify_manifest(manifest, WORDLIST)
            self.assertTrue(any("sha256" in error for error in errors), errors)

    def test_default_manifest_is_valid_fallback(self) -> None:
        self.assertEqual(wenet_corpus.verify_manifest(MANIFEST, WORDLIST), [])
        document = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(document["summary"]["human_speakers"], 0)
        self.assertEqual(document["summary"]["synthetic_assets"], 5)
        self.assertEqual(document["summary"]["hvpt_items"], 0)
        self.assertTrue(document["summary"]["waivers"])

    def test_curriculum_prefers_human_audio_when_manifest_has_it(self) -> None:
        pack = yaml.safe_load((DATA / "scenarios.yaml").read_text(encoding="utf-8"))
        paths = {
            name: yaml.safe_load((DATA / f"{name}.yaml").read_text(encoding="utf-8"))
            for name in (
                "sentences",
                "skills",
                "lexicon",
                "wordlist",
                "practice-bank",
                "teaching-scripts",
                "contrasts",
                "audio-manifest",
                "rubrics",
            )
        }
        base_pack = curriculum.PackData.from_documents({**paths, "scenarios": pack})
        scenario = next(iter(base_pack.scenarios))
        word_ids = base_pack.words_for_scenario(scenario)
        tones = [str(base_pack.word_by_id[word_id].get("tone5")) for word_id in word_ids]
        tone5 = max(set(tones), key=tones.count)
        real = {
            "id": "aud-real-w0003-hvpt",
            "kind": "hvpt",
            "item_id": "w0003",
            "speaker_id": "wsw-test",
            "source": "wenetspeech-wu",
            "tone5": tone5,
            "license": "CC-BY-4.0",
            "license_evidence": "test",
            "consent": True,
            "split": "train",
            "variety": "上海",
            "file": "audio/test.wav",
            "sha256": "0" * 64,
            "duration_ms": 500,
        }
        paths["audio-manifest"]["assets"].append(real)
        documents = {**paths, "scenarios": pack}
        pack_with_real = curriculum.PackData.from_documents(documents)
        synthetic_choice = base_pack.audio_for_scenario(scenario)
        self.assertIsNotNone(synthetic_choice)
        self.assertTrue(str(synthetic_choice).startswith("aud-"))
        self.assertEqual(pack_with_real.audio_for_scenario(scenario), real["id"])
        self.assertEqual(
            curriculum.derive_audio_status([f"audio:{real['id']}"], pack_with_real),
            "available",
        )


if __name__ == "__main__":
    unittest.main()
