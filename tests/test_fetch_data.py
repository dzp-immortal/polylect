"""Tests for dataset lookup and fetch_data (P01)."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from scripts import dataset, fetch_data


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class DatasetLookupTest(unittest.TestCase):
    """Lookup order is reference -> cache -> error, with hash checks."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = dataset.Source(
            id="demo",
            url="https://example.invalid/demo",
            commit="0" * 40,
            version="1",
            sha256="not-a-real-hash",
            cache_name="demo.yaml",
            reference_name="demo-1.yaml",
        )

    def test_reference_wins_over_cache(self) -> None:
        self.source = _source_for(b"reference")
        ref = self.root / "ref"
        cache = self.root / "cache"
        _write(ref / "data" / self.source.reference_name, b"reference")
        _write(cache / self.source.cache_name, b"cache")
        path, origin = dataset.locate(self.source, reference=ref, cache=cache)
        self.assertEqual(origin, "reference")
        self.assertEqual(path.read_bytes(), b"reference")

    def test_cache_used_when_reference_missing(self) -> None:
        self.source = _source_for(b"cache")
        cache = self.root / "cache"
        _write(cache / self.source.cache_name, b"cache")
        path, origin = dataset.locate(self.source, reference=self.root / "empty", cache=cache)
        self.assertEqual(origin, "cache")
        self.assertEqual(path.read_bytes(), b"cache")

    def test_missing_everywhere_is_an_error(self) -> None:
        with self.assertRaises(dataset.DatasetError) as ctx:
            dataset.locate(self.source, reference=self.root / "empty", cache=self.root / "none")
        self.assertIn("fetch_data.py", str(ctx.exception))

    def test_corrupt_reference_is_rejected_not_skipped(self) -> None:
        self.source = _source_for(b"good")
        ref = self.root / "ref"
        _write(ref / "data" / self.source.reference_name, b"tampered")
        with self.assertRaises(dataset.DatasetError) as ctx:
            dataset.locate(self.source, reference=ref, cache=self.root / "cache")
        self.assertIn("sha256 mismatch", str(ctx.exception))


class FetchDataTest(unittest.TestCase):
    """fetch_data copies, verifies, and never leaves partial files."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = _source_for(b"payload")
        self.reference = self.root / "ref"
        self.cache = self.root / "cache"
        _write(self.reference / "data" / self.source.reference_name, b"payload")

    def test_offline_succeeds_from_reference(self) -> None:
        resolved = fetch_data.resolve(
            self.source, reference=self.reference, cache=self.cache, offline=True
        )
        self.assertEqual(resolved.origin, "reference")
        self.assertEqual((self.cache / self.source.cache_name).read_bytes(), b"payload")

    def test_offline_succeeds_from_existing_cache(self) -> None:
        _write(self.cache / self.source.cache_name, b"payload")
        resolved = fetch_data.resolve(
            self.source, reference=self.root / "empty", cache=self.cache, offline=True
        )
        self.assertEqual(resolved.origin, "cache")

    def test_offline_without_data_fails_with_hint(self) -> None:
        with self.assertRaises(dataset.DatasetError) as ctx:
            fetch_data.resolve(
                self.source, reference=self.root / "empty", cache=self.cache, offline=True
            )
        self.assertIn("--offline", str(ctx.exception))

    def test_corrupt_cache_is_refreshed_from_reference(self) -> None:
        _write(self.cache / self.source.cache_name, b"stale")
        resolved = fetch_data.resolve(
            self.source, reference=self.reference, cache=self.cache, offline=True
        )
        self.assertEqual(resolved.origin, "reference")
        self.assertEqual((self.cache / self.source.cache_name).read_bytes(), b"payload")

    def test_manifest_records_provenance(self) -> None:
        resolved = fetch_data.resolve(
            self.source, reference=self.reference, cache=self.cache, offline=True
        )
        path = fetch_data.write_manifest([resolved], self.cache)
        text = path.read_text(encoding="utf-8")
        for needle in ("demo", self.source.url, self.source.commit, self.source.sha256):
            self.assertIn(needle, text)

    def test_download_from_file_url_is_atomic(self) -> None:
        payload = b"downloaded"
        origin = self.root / "origin.yaml"
        _write(origin, payload)
        source = _source_for(payload, url=origin.as_uri())
        resolved = fetch_data.resolve(
            source, reference=None, cache=self.cache, offline=False
        )
        self.assertEqual(resolved.origin, "download")
        self.assertEqual((self.cache / source.cache_name).read_bytes(), payload)
        self.assertEqual(list(self.cache.glob(".*.tmp-*")), [])

    def test_failed_download_leaves_no_partial_file(self) -> None:
        origin = self.root / "origin.yaml"
        _write(origin, b"wrong bytes")
        source = _source_for(b"expected bytes", url=origin.as_uri())
        with self.assertRaises(dataset.DatasetError):
            fetch_data.resolve(source, reference=None, cache=self.cache, offline=False)
        self.assertFalse((self.cache / source.cache_name).exists())
        self.assertEqual(list(self.cache.glob(".*.tmp-*")), [])

    def test_cli_offline_fails_cleanly_without_cache(self) -> None:
        code = fetch_data.main(
            [
                "--offline",
                "--cache-dir",
                str(self.cache),
                "--reference-dir",
                str(self.root / "none"),
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse((self.cache / "SOURCES.yaml").exists())


def _source_for(payload: bytes, *, url: str = "https://example.invalid/demo") -> dataset.Source:
    digest = hashlib.sha256(payload).hexdigest()
    return dataset.Source(
        id="demo",
        url=url,
        commit="0" * 40,
        version="1",
        sha256=digest,
        cache_name="demo.yaml",
        reference_name="demo-1.yaml",
    )


if __name__ == "__main__":
    unittest.main()
