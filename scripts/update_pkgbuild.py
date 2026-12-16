#!/usr/bin/env python3
"""Regenerate the Arch PKGBUILD fields from a release tag (T28 packaging).

The PKGBUILD must point at one immutable tarball with a matching checksum.
Both are derived from the tag, so a bump is a one-line change of `TAG`
followed by this script. Run from the repository root:

    python3 scripts/update_pkgbuild.py --tag v0.0.1-preview.9
    python3 scripts/update_pkgbuild.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKGBUILD = ROOT / "packaging" / "arch" / "PKGBUILD"
REPOSITORY = "https://github.com/dzp-immortal/polylect"

# Arch compares versions with vercmp: 0.0.1preview.3 < 0.0.1, which is
# what a preview must be. A dot before the word (0.0.1.preview) would sort
# *above* the release, so the tag is rewritten without it.
TAG_PATTERN = re.compile(r"^v(\d+\.\d+\.\d+)-preview\.(\d+)$")


def pkgver_for(tag: str) -> str:
    match = TAG_PATTERN.match(tag)
    if match is None:
        raise ValueError(f"tag {tag!r} is not vX.Y.Z-preview.N")
    return f"{match.group(1)}preview.{match.group(2)}"


def tarball_url(tag: str) -> str:
    return f"{REPOSITORY}/archive/refs/tags/{tag}.tar.gz"


def digest(url: str) -> str:
    request = urllib.request.Request(url, method="GET")
    hasher = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=60) as response:
        for block in iter(lambda: response.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def update(text: str, tag: str, checksum: str) -> str:
    version = pkgver_for(tag)
    text = re.sub(r"^pkgver=.*$", f"pkgver={version}", text, flags=re.MULTILINE)
    text = re.sub(
        r'^source=\(".*"\)$',
        f'source=("$pkgname-$pkgver.tar.gz::{REPOSITORY}/archive/refs/tags/{tag}.tar.gz")',
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r"^sha256sums=\('.*'\)$",
        f"sha256sums=('{checksum}')",
        text,
        flags=re.MULTILINE,
    )
    return re.sub(r'cd "\$srcdir/polylect-[^"]+"', f'cd "$srcdir/polylect-{tag[1:]}"', text)


def current_tag(text: str) -> str | None:
    match = re.search(r"archive/refs/tags/(v[^\"]+)\.tar\.gz", text)
    return match.group(1) if match else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", help="release tag, e.g. v0.0.1-preview.9")
    parser.add_argument("--check", action="store_true", help="verify the checksum only")
    args = parser.parse_args()

    text = PKGBUILD.read_text(encoding="utf-8")
    tag = args.tag or current_tag(text)
    if tag is None:
        print("error: PKGBUILD has no source tag", file=sys.stderr)
        return 1
    if args.tag is not None:
        text = update(text, tag, "0" * 64)
    checksum = digest(tarball_url(tag))

    recorded = re.search(r"sha256sums=\('([0-9a-f]{64})'\)", text)
    if args.check:
        if recorded is None or recorded.group(1) != checksum:
            print(f"error: checksum for {tag} is stale", file=sys.stderr)
            return 1
        print(f"ok: PKGBUILD checksum matches {tag}")
        return 0

    updated = update(text, tag, checksum)
    PKGBUILD.write_text(updated, encoding="utf-8")
    print(f"updated {PKGBUILD.relative_to(ROOT)}: {pkgver_for(tag)} {checksum[:16]}…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
