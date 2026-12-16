"""Arch packaging contract tests (T28)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKGBUILD = ROOT / "packaging" / "arch" / "PKGBUILD"
SCRIPT = ROOT / "scripts" / "update_pkgbuild.py"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def field(name: str) -> str:
    match = re.search(rf"^{name}=(.*)$", read(PKGBUILD), flags=re.MULTILINE)
    assert match is not None, name
    return match.group(1).strip()


class PkgbuildTest(unittest.TestCase):
    def test_preview_version_sorts_below_the_release(self) -> None:
        # Arch vercmp: 0.0.1preview.9 < 0.0.1, but 0.0.1.preview.9 > 0.0.1.
        # A dot before "preview" would let a preview outrank the release.
        self.assertEqual(field("pkgver"), "0.0.1preview.9")
        self.assertNotIn(".preview", field("pkgver"))

    def test_source_is_one_pinned_tarball(self) -> None:
        source = field("source")
        self.assertIn(
            "::https://github.com/dzp-immortal/polylect/archive/refs/tags/"
            "v0.0.1-preview.9.tar.gz",
            source,
        )
        self.assertNotIn("$REPOSITORY", source, "makepkg does not define $REPOSITORY")
        self.assertNotIn("git+", source, "a moving git source is not reproducible")

    def test_checksum_is_a_full_sha256(self) -> None:
        digest = re.search(r"sha256sums=\('([^']+)'\)", read(PKGBUILD))
        self.assertIsNotNone(digest)
        assert digest is not None
        self.assertRegex(digest.group(1), r"^[0-9a-f]{64}$")

    def test_licence_and_core_package_are_declared(self) -> None:
        self.assertEqual(field("license"), "('GPL-3.0-only')")
        self.assertIn("alsa-lib", field("depends"))
        self.assertIn("rust>=1.88", field("makedepends"))

    def test_install_targets_the_documented_path(self) -> None:
        text = read(PKGBUILD)
        self.assertIn('install -Dm755 target/release/app-tui "$pkgdir/usr/bin/polylect-tui"', text)
        self.assertIn("usr/share/licenses/$pkgname/LICENSE", text)

    def test_tests_run_before_packaging(self) -> None:
        self.assertIn("cargo test --frozen -p app-tui", read(PKGBUILD))

    def test_script_and_pkgbuild_agree(self) -> None:
        text = read(SCRIPT)
        self.assertIn("v(\\d+\\.\\d+\\.\\d+)-preview\\.(\\d+)", text)
        self.assertIn('f"{match.group(1)}preview.{match.group(2)}"', text)


if __name__ == "__main__":
    unittest.main()
