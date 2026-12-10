"""Fetch and verify the pinned datasets used by the Shanghai pack.

Resolution order is reference snapshot -> cache -> network. Downloads
are atomic: bytes land in a temporary file, are hash-checked, and only
then replace the cache entry, so a failed fetch never leaves a partial
file behind. This is the only script in the repository allowed to use
the network.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml  # type: ignore[import-untyped]

try:
    from scripts.dataset import (
        SOURCES,
        DatasetError,
        Source,
        default_cache_dir,
        locate,
        reference_dir,
        sha256_file,
        verify,
    )
except ModuleNotFoundError:  # direct execution: python3 scripts/fetch_data.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.dataset import (
        SOURCES,
        DatasetError,
        Source,
        default_cache_dir,
        locate,
        reference_dir,
        sha256_file,
        verify,
    )


@dataclass(frozen=True)
class Resolved:
    """Where a dataset file came from after resolution."""

    source: Source
    path: Path
    origin: str


def _atomic_copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(f".{dest.name}.tmp-{os.getpid()}")
    try:
        shutil.copyfile(src, temp)
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)


def _atomic_download(source: Source, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(f".{dest.name}.tmp-{os.getpid()}")
    try:
        with urllib.request.urlopen(source.url, timeout=120) as response, temp.open("wb") as handle:
            shutil.copyfileobj(response, handle)
        verify(temp, source)
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)


def resolve(
    source: Source,
    *,
    reference: Path | None,
    cache: Path,
    offline: bool,
) -> Resolved:
    """Resolve one source, copying into the cache when needed."""
    cached = cache / source.cache_name

    if reference is not None:
        candidate = reference / "data" / source.reference_name
        if candidate.is_file():
            verify(candidate, source)
            _atomic_copy(candidate, cached)
            return Resolved(source, cached, "reference")

    if cached.is_file():
        try:
            verify(cached, source)
        except DatasetError:
            if offline:
                raise
            cached.unlink()
        else:
            return Resolved(source, cached, "cache")

    if offline:
        raise DatasetError(
            f"{source.id}: missing from reference and cache; "
            f"run without --offline to download {source.url}"
        )

    _atomic_download(source, cached)
    return Resolved(source, cached, "download")


def write_manifest(resolved: Sequence[Resolved], cache: Path) -> Path:
    """Write ``SOURCES.yaml`` next to the cached files."""
    manifest = {
        "schema_version": 1,
        "generated_by": "scripts/fetch_data.py",
        "sources": [
            {
                "id": item.source.id,
                "cache_file": item.source.cache_name,
                "origin": item.origin,
                "url": item.source.url,
                "commit": item.source.commit,
                "version": item.source.version,
                "sha256": item.source.sha256,
            }
            for item in resolved
        ],
    }
    path = cache / "SOURCES.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=True),
        encoding="utf-8",
    )
    return path


def _default_reference(value: str | None) -> Path | None:
    if value:
        return Path(value).expanduser()
    return reference_dir()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="cache directory (default: $POLYLECT_CACHE or ~/.cache/shk)",
    )
    parser.add_argument(
        "--reference-dir",
        default=None,
        help="reference snapshot root (default: $POLYLECT_REF)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="never use the network; fail if a file is missing",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="verify existing files without copying or downloading",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cache = (args.cache_dir or default_cache_dir()).expanduser()
    reference = _default_reference(args.reference_dir)

    resolved: list[Resolved] = []
    try:
        for source in SOURCES:
            if args.verify:
                path, origin = locate(source, reference=reference, cache=cache)
                if sha256_file(path) != source.sha256:  # defensive; locate verifies
                    raise DatasetError(f"{source.id}: verification failed for {path}")
                resolved.append(Resolved(source, path, origin))
                print(f"{source.id}: {origin} {path}")
            else:
                item = resolve(source, reference=reference, cache=cache, offline=args.offline)
                resolved.append(item)
                print(f"{source.id}: {item.origin} {item.path}")
    except (DatasetError, OSError, urllib.error.URLError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    if args.verify:
        print(f"ok: verified {len(resolved)} sources")
    else:
        manifest = write_manifest(resolved, cache)
        print(f"ok: wrote {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
