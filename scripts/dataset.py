"""Dataset registry and lookup for the Shanghai pack.

One place defines the pinned upstream files and how to find them on
disk. Lookup order matches the pack contract:

1. ``$POLYLECT_REF/data/<reference name>`` (read-only snapshot)
2. ``~/.cache/shk/<cache name>`` (rebuildable cache)
3. download by ``scripts/fetch_data.py`` (the only networked script)

Nothing here performs network access; importing this module is safe
for offline builds.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path


class DatasetError(RuntimeError):
    """Raised when a dataset is missing or fails verification."""


@dataclass(frozen=True)
class Source:
    """A pinned upstream file and the names it uses on disk."""

    id: str
    url: str
    commit: str
    version: str
    sha256: str
    cache_name: str
    reference_name: str


SOURCES: tuple[Source, ...] = (
    Source(
        id="ngli",
        url=(
            "https://raw.githubusercontent.com/NGLI/rime-wugniu_zaonhe/"
            "master/wugniu_zaonhe.dict.yaml"
        ),
        commit="121bce801f598c95536bf22312dabbc6bcde9b48",
        version="2026.10.16",
        sha256="c7e06298071622ebe1dd78af4ad4e8dbd21d061bfa8255ff036b2095fe2bc039",
        cache_name="ngli.dict.yaml",
        reference_name="ngli-wugniu_zaonhe-2026.10.16.dict.yaml",
    ),
    Source(
        id="guangyun",
        url=(
            "https://raw.githubusercontent.com/nk2028/qieyun-data/"
            "master/src/%E5%BB%A3%E9%9F%BB(20170209).csv"
        ),
        commit="21585e22c8a730ca2fd175112f4d18e16d5ce578",
        version="20170209",
        sha256="21656dca1ecab4a1b52506f1900431e684e66d10a6bf6d14d910d5f29b22be08",
        cache_name="guangyun.csv",
        reference_name="guangyun-20170209.csv",
    ),
    Source(
        id="qieyun_zaonhe",
        url=(
            "https://raw.githubusercontent.com/wugniu/rime-qieyun_zaonhe/"
            "master/qieyun_zaonhe.dict.yaml"
        ),
        commit="3f2c173199eeddb34429f6a1d0f1344acbfd8273",
        version="2022-07-17",
        sha256="9f390808f4466685e1567b8b17edca0b6f60f36a149747af8ca9459170d2caab",
        cache_name="qieyun_zaonhe.dict.yaml",
        reference_name="qieyun_zaonhe.dict.yaml",
    ),
)

SOURCES_BY_ID: dict[str, Source] = {source.id: source for source in SOURCES}


def sha256_file(path: Path) -> str:
    """Return the hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path, source: Source) -> None:
    """Raise :class:`DatasetError` unless ``path`` matches the pinned digest."""
    if not path.is_file():
        raise DatasetError(f"{source.id}: missing file {path}")
    actual = sha256_file(path)
    if actual != source.sha256:
        raise DatasetError(
            f"{source.id}: sha256 mismatch for {path} "
            f"(expected {source.sha256}, got {actual})"
        )


def default_cache_dir() -> Path:
    """Cache directory, overridable with ``$POLYLECT_CACHE``."""
    override = os.environ.get("POLYLECT_CACHE")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".cache" / "shk"


def reference_dir() -> Path | None:
    """Reference snapshot directory, set via ``$POLYLECT_REF``."""
    override = os.environ.get("POLYLECT_REF")
    if override:
        return Path(override).expanduser()
    return None


def locate(
    source: Source,
    *,
    reference: Path | None = None,
    cache: Path | None = None,
) -> tuple[Path, str]:
    """Find ``source`` without network access.

    Returns the path and where it came from (``reference`` or ``cache``).
    Both candidates are hash-verified; a corrupted file is an error,
    never a silent fallback.
    """
    ref_root = reference if reference is not None else reference_dir()
    cache_root = cache if cache is not None else default_cache_dir()

    if ref_root is not None:
        candidate = ref_root / "data" / source.reference_name
        if candidate.is_file():
            verify(candidate, source)
            return candidate, "reference"

    cached = cache_root / source.cache_name
    if cached.is_file():
        verify(cached, source)
        return cached, "cache"

    raise DatasetError(
        f"{source.id}: not found. Set POLYLECT_REF to the reference snapshot, "
        f"or run `python3 scripts/fetch_data.py` to populate {cache_root}."
    )
