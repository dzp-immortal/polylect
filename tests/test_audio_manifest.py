"""Tests for the audio manifest and its degraded (0.0.0) mode (P16).

PR24 / PS10: a manifest is mandatory even when there is no audio.
0.0.0 ships synthesised tone sweeps and marks segmental HVPT as
"not tested"; it never pretends TTS is a human voice, and licence or
consent gaps keep an asset out of HVPT.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from scripts.audio_manifest import (
    KINDS,
    AudioError,
    build,
    build_synthetic,
    validate,
    write,
)

ALL_TONES = [
    ("w0001", tone) for tone in ("YinPing", "YinQu", "YangQu", "YinRu", "YangRu")
]


def _asset(**overrides: Any) -> dict[str, Any]:
    asset = {
        "id": "aud-w0001-demo-s01",
        "kind": "demo",
        "item_id": "w0001",
        "speaker_id": "s01",
        "file": "audio/w0001-s01.wav",
        "license": "CC-BY-4.0",
        "consent": True,
        "source": "self_recorded",
        "sha256": "0" * 64,
        "duration_ms": 820,
    }
    asset.update(overrides)
    return asset


def _document(assets: list[dict[str, Any]], **summary: Any) -> dict[str, Any]:
    base = {"speakers": 0, "demo_items": 0, "hvpt_items": 0, "waivers": []}
    base.update(summary)
    return {
        "schema_version": 1,
        "generated_by": "scripts/audio_manifest.py",
        "assets": assets,
        "summary": base,
    }


class KindTest(unittest.TestCase):
    def test_kinds_are_exactly_three(self) -> None:
        self.assertEqual(KINDS, ("demo", "hvpt", "tone_sweep"))

    def test_unknown_kind_is_rejected(self) -> None:
        document = _document([_asset(kind="narration")])
        self.assertTrue(validate(document, {"w0001"}))


class ItemTest(unittest.TestCase):
    def test_unknown_item_is_rejected(self) -> None:
        document = _document([_asset(item_id="w9999")])
        self.assertTrue(validate(document, {"w0001"}))

    def test_known_item_passes(self) -> None:
        document = _document([_asset()], speakers=1, demo_items=1)
        self.assertEqual(validate(document, {"w0001"}), [])


class LicenseTest(unittest.TestCase):
    def test_hvpt_without_license_fails(self) -> None:
        document = _document(
            [_asset(kind="hvpt", license="")], speakers=1, hvpt_items=1
        )
        self.assertTrue(validate(document, {"w0001"}))

    def test_hvpt_without_consent_fails(self) -> None:
        document = _document(
            [_asset(kind="hvpt", consent=False)], speakers=1, hvpt_items=1
        )
        self.assertTrue(validate(document, {"w0001"}))

    def test_demo_without_license_is_allowed(self) -> None:
        document = _document([_asset(license="")], speakers=1, demo_items=1)
        self.assertEqual(validate(document, {"w0001"}), [])


class HvptCountTest(unittest.TestCase):
    def test_five_speakers_pass(self) -> None:
        assets = [
            _asset(kind="hvpt", id=f"aud-w0001-hvpt-s{index:02d}", speaker_id=f"s{index:02d}")
            for index in range(5)
        ]
        document = _document(assets, speakers=5, hvpt_items=5)
        self.assertEqual(validate(document, {"w0001"}), [])

    def test_four_speakers_fail(self) -> None:
        assets = [
            _asset(kind="hvpt", id=f"aud-w0001-hvpt-s{index:02d}", speaker_id=f"s{index:02d}")
            for index in range(4)
        ]
        document = _document(assets, speakers=4, hvpt_items=4)
        self.assertTrue(validate(document, {"w0001"}))


class SummaryAndCorpusTest(unittest.TestCase):
    def test_synthetic_summary_separates_human_and_synthetic(self) -> None:
        document = build_synthetic(ALL_TONES)
        summary = document["summary"]
        self.assertEqual(summary["speakers"], 0)
        self.assertEqual(summary["human_speakers"], 0)
        self.assertEqual(summary["synthetic_assets"], len(document["assets"]))
        self.assertEqual(summary["tone_sweeps"], len(document["assets"]))

    def test_synthetic_hvpt_is_rejected(self) -> None:
        document = _document(
            [_asset(kind="hvpt", source="synthesised", speaker_id="synthetic")],
            speakers=1,
            hvpt_items=1,
        )
        errors = validate(document, {"w0001"})
        self.assertTrue(any("synthetic" in error for error in errors), errors)

    def test_corpus_asset_requires_provenance_and_valid_split(self) -> None:
        corpus_asset = _asset(
            kind="hvpt",
            source="wenetspeech-wu",
            speaker_id="wsw-test",
            variety="上海",
            split="train",
            license_evidence="licence.pdf",
            consent=True,
            sha256="a" * 64,
            duration_ms=500,
        )
        document = _document([corpus_asset], speakers=1, hvpt_items=1)
        errors = validate(document, {"w0001"})
        # Only the per-item/human speaker quota is missing; provenance is complete.
        self.assertFalse(any("license_evidence" in error for error in errors), errors)
        corpus_asset["split"] = "invalid"
        errors = validate(document, {"w0001"})
        self.assertTrue(any("split must be" in error for error in errors), errors)

    def test_speaker_cannot_span_splits(self) -> None:
        assets = [
            _asset(
                kind="hvpt",
                id=f"aud-w0001-hvpt-s{index:02d}",
                speaker_id=f"s{index:02d}",
                source="wenetspeech-wu",
                variety="上海",
                split="train",
                license_evidence="licence.pdf",
                consent=True,
                sha256="a" * 64,
                duration_ms=500,
            )
            for index in range(5)
        ]
        assets.append(
            _asset(
                kind="hvpt",
                id="aud-w0001-hvpt-s00-test",
                speaker_id="s00",
                source="wenetspeech-wu",
                variety="上海",
                split="test",
                license_evidence="licence.pdf",
                consent=True,
                sha256="a" * 64,
                duration_ms=500,
            )
        )
        document = _document(assets, speakers=5, hvpt_items=6)
        errors = validate(document, {"w0001"})
        self.assertTrue(any("multiple splits" in error for error in errors), errors)


class FallbackTest(unittest.TestCase):
    def test_synthetic_document_declares_the_waiver(self) -> None:
        document = build_synthetic([("w0001", "YinPing"), ("w0002", "YinQu")])
        self.assertTrue(document["summary"]["waivers"])
        waiver = document["summary"]["waivers"][0]
        self.assertIn("hvpt", waiver["asset"])
        self.assertIn("合成", waiver["reason"])

    def test_synthetic_document_has_no_hvpt_assets(self) -> None:
        document = build_synthetic(ALL_TONES)
        self.assertFalse([asset for asset in document["assets"] if asset["kind"] == "hvpt"])

    def test_synthetic_tone_sweeps_are_synthesised_not_recorded(self) -> None:
        document = build_synthetic(ALL_TONES)
        sweeps = [asset for asset in document["assets"] if asset["kind"] == "tone_sweep"]
        self.assertTrue(sweeps)
        self.assertTrue(all(asset["source"] == "synthesised" for asset in sweeps))

    def test_synthetic_document_is_valid(self) -> None:
        document = build_synthetic([("w0001", "YinPing"), ("w0002", "YinQu")])
        self.assertEqual(validate(document, {"w0001", "w0002"}), [])

    def test_tone_sweep_covers_every_surface_tone(self) -> None:
        document = build_synthetic(ALL_TONES)
        tones = {asset["tone5"] for asset in document["assets"] if asset["kind"] == "tone_sweep"}
        self.assertEqual(tones, {"YinPing", "YinQu", "YangQu", "YinRu", "YangRu"})


class ShapeTest(unittest.TestCase):
    def test_every_asset_has_required_fields(self) -> None:
        document = build_synthetic(ALL_TONES)
        for asset in document["assets"]:
            for field in ("id", "kind", "item_id", "speaker_id", "file", "license", "consent"):
                self.assertIn(field, asset)

    def test_ids_are_unique(self) -> None:
        document = build_synthetic([("w0001", "YinPing"), ("w0002", "YinQu")])
        ids = [asset["id"] for asset in document["assets"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_summary_counts_match_assets(self) -> None:
        document = build_synthetic(ALL_TONES)
        tone_sweeps = [asset for asset in document["assets"] if asset["kind"] == "tone_sweep"]
        self.assertEqual(document["summary"]["tone_sweeps"], len(tone_sweeps))


class BuildTest(unittest.TestCase):
    def test_build_rejects_duplicate_ids(self) -> None:
        with self.assertRaises(AudioError):
            build([_asset(), _asset()])

    def test_write_is_deterministic(self) -> None:
        document = build_synthetic(ALL_TONES)
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "a.yaml"
            second = Path(directory) / "b.yaml"
            write(document, first)
            write(document, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())


if __name__ == "__main__":
    unittest.main()
