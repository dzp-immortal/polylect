#!/usr/bin/env python3
"""Verify the release packaging contract (T28).

Three things are checked, in order of what would actually break a release:

1. **Content version** — `CONTENT_VERSION` must be embedded, match
   `VERSION`, and be reachable from the app so an old `Attempt` can be
   flagged (PR21).
2. **Packaged ABIs** — the APK must carry a `libengine_ffi.so` per ABI
   and the shared fixture asset, and must request no network permission.
3. **Reproducible build** — building twice from the same sources must
   produce the same native library bytes, and the Gradle/Cargo inputs
   must be pinned (`Cargo.lock`, wrapper distribution, dependency
   versions without ranges).

Run from the repository root after `scripts/build_android.py`:

    python3 scripts/check_android_release.py --apk <path>
    python3 scripts/check_android_release.py --reproducible
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "app-android"
APP = ANDROID / "app"
VERSION = ROOT / "VERSION"
APP_BUILD = APP / "build.gradle.kts"
GRADLE_WRAPPER = ANDROID / "gradle" / "wrapper" / "gradle-wrapper.properties"
CARGO_LOCK = ROOT / "Cargo.lock"
FIXTURE = ROOT / "engine" / "tests" / "fixtures" / "takes.tsv"
CONTENT = ROOT / "app-tui" / "data" / "content.tsv"
TEMPLATES = ROOT / "app-tui" / "data" / "tone_templates.tsv"
LESSONS = ROOT / "app-tui" / "data" / "lessons.tsv"
ACTIVITIES = ROOT / "app-tui" / "data" / "activities.tsv"
LIB = "libengine_ffi.so"
ABIS = ("arm64-v8a", "x86_64")

# A release `.so` is hundreds of kilobytes; anything smaller means the
# copy failed or a debug stub slipped in.
MIN_LIBRARY_BYTES = 100_000


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_version(errors: list[str]) -> str:
    version = read(VERSION).strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        errors.append(f"VERSION is not x.y.z: {version!r}")
    if f'versionName = "{version}"' not in read(APP_BUILD):
        errors.append(f"app build.gradle.kts versionName does not match VERSION {version}")
    if 'buildConfigField("String", "CONTENT_VERSION"' not in read(APP_BUILD):
        errors.append("build.gradle.kts must embed CONTENT_VERSION")
    if 'BuildConfig.CONTENT_VERSION' not in read(
        APP / "src" / "main" / "kotlin" / "org" / "polylect" / "app" / "MainActivity.kt"
    ):
        errors.append("the UI must read BuildConfig.CONTENT_VERSION")
    return version


def check_pinned(errors: list[str]) -> None:
    wrapper = read(GRADLE_WRAPPER)
    match = re.search(r"distributionUrl=.*?gradle-([0-9.]+)-", wrapper)
    if match is None:
        errors.append("gradle wrapper does not pin a distribution version")
    build = read(APP_BUILD)
    # `+` anywhere would float a version and break reproducibility.
    for dependency in re.findall(r'implementation\("([^"]+)"\)', build):
        if ":" in dependency and "+" in dependency.split("@")[0]:
            errors.append(f"floating dependency: {dependency}")
    if not CARGO_LOCK.is_file():
        errors.append("Cargo.lock is missing")
    elif 'name = "engine-ffi"' not in read(CARGO_LOCK):
        errors.append("Cargo.lock does not lock engine-ffi")


def check_apk(errors: list[str], apk: Path) -> None:
    if not apk.is_file():
        errors.append(f"missing APK: {apk}")
        return
    with zipfile.ZipFile(apk) as archive:
        names = archive.namelist()
        for abi in ABIS:
            member = f"lib/{abi}/{LIB}"
            if member not in names:
                errors.append(f"APK is missing {member}")
                continue
            size = archive.getinfo(member).file_size
            if size < MIN_LIBRARY_BYTES:
                errors.append(f"APK {member} looks too small ({size} bytes)")
        if "assets/takes.tsv" in names or "takes.tsv" in names:
            errors.append("test fixture takes.tsv must not be packaged in the APK")
        for name in ("content.tsv", "tone_templates.tsv", "lessons.tsv", "activities.tsv"):
            if name in names:
                errors.append(f"APK asset {name} is duplicated at archive root")
        for asset_name, source in (
            ("assets/content.tsv", CONTENT),
            ("assets/tone_templates.tsv", TEMPLATES),
            ("assets/lessons.tsv", LESSONS),
            ("assets/activities.tsv", ACTIVITIES),
        ):
            if asset_name not in names:
                errors.append(f"APK is missing {asset_name}")
            elif archive.read(asset_name) != source.read_bytes():
                errors.append(
                    f"APK asset {asset_name} differs from {source.relative_to(ROOT)}"
                )
        if "assets/dexopt/baseline.prof" not in names:
            errors.append("APK is missing the baseline profile")
    manifest = (APP / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
    if "android.permission.INTERNET" in manifest:
        errors.append("manifest requests INTERNET")


def check_reproducible(errors: list[str]) -> None:
    """Rebuild the native library and compare its hash."""
    lib = APP / "src" / "main" / "jniLibs" / "arm64-v8a" / LIB
    if not lib.is_file():
        errors.append("cannot check reproducibility: no packaged library")
        return
    before = sha256(lib)
    cargo = shutil_which("cargo")
    if cargo is None:
        errors.append("cargo is not on PATH")
        return
    environment = dict(os.environ)
    # `cargo ndk` is a subcommand resolved from PATH. When CARGO_HOME points
    # at a non-default location its bin directory may not be on PATH yet.
    cargo_home = environment.get("CARGO_HOME")
    if cargo_home:
        bin_dir = str(Path(cargo_home) / "bin")
        path = environment.get("PATH", "")
        if bin_dir not in path.split(os.pathsep):
            environment["PATH"] = bin_dir + os.pathsep + path
    result = subprocess.run(
        [cargo, "ndk", "-t", "arm64-v8a", "build", "--release", "-p", "engine-ffi"],
        cwd=ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        tail = result.stderr.strip().splitlines()
        errors.append("rebuild failed: " + (tail[-1] if tail else "unknown"))
        return
    rebuilt = ROOT / "target" / "aarch64-linux-android" / "release" / LIB
    if not rebuilt.is_file():
        errors.append("rebuild produced no library")
        return
    after = sha256(rebuilt)
    if before != after:
        errors.append(f"native library is not reproducible: {before} vs {after}")
    else:
        print(f"reproducible: {LIB} {before[:16]}")


def shutil_which(name: str) -> str | None:
    return shutil.which(name)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", type=Path, default=None)
    parser.add_argument("--reproducible", action="store_true")
    args = parser.parse_args()
    errors: list[str] = []
    version = check_version(errors)
    check_pinned(errors)
    if args.apk is not None:
        check_apk(errors, args.apk)
    if args.reproducible:
        check_reproducible(errors)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    print(f"ok: release packaging {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
