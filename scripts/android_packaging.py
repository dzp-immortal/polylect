#!/usr/bin/env python3
"""Check the Android packaging contract (T28).

Static checks that need no emulator: the audio configuration, the
manifest permissions, the absence of network and telemetry libraries, the
licence layering and the pinned toolchain. Run from the repository root:

    python3 scripts/android_packaging.py --check
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "app-android"
APP = ANDROID / "app"
AUDIO = APP / "src" / "main" / "kotlin" / "org" / "polylect" / "app" / "AudioConfig.kt"
MANIFEST = APP / "src" / "main" / "AndroidManifest.xml"
APP_BUILD = APP / "build.gradle.kts"
ROOT_BUILD = ANDROID / "build.gradle.kts"
GRADLE_WRAPPER = ANDROID / "gradle" / "wrapper" / "gradle-wrapper.properties"
CARGO_LOCK = ROOT / "Cargo.lock"
FIXTURE = ROOT / "engine" / "tests" / "fixtures" / "takes.tsv"
ASSET = APP / "src" / "main" / "assets" / "takes.tsv"
CONTENT = APP / "src" / "main" / "assets" / "content.tsv"
TEMPLATES = APP / "src" / "main" / "assets" / "tone_templates.tsv"
LESSONS = APP / "src" / "main" / "assets" / "lessons.tsv"
ACTIVITIES = APP / "src" / "main" / "assets" / "activities.tsv"
TUI_CONTENT = ROOT / "app-tui" / "data" / "content.tsv"
TUI_TEMPLATES = ROOT / "app-tui" / "data" / "tone_templates.tsv"
TUI_LESSONS = ROOT / "app-tui" / "data" / "lessons.tsv"
TUI_ACTIVITIES = ROOT / "app-tui" / "data" / "activities.tsv"
FASTLANE = ANDROID / "fastlane" / "metadata" / "android" / "en-US" / "full_description.txt"

EXPECTED = {
    "AUDIO_SOURCE": 6,
    "SAMPLE_RATE": 48_000,
    "CHANNEL_COUNT": 1,
    "ENCODING": 2,
    "AGC": False,
    "NOISE_SUPPRESSOR": False,
    "ECHO_CANCELLER": False,
}

NETWORK_MARKERS = (
    "okhttp",
    "retrofit",
    "ktor",
    "volley",
    "firebase",
    "crashlytics",
    "sentry",
    "play-services",
    "appcenter",
)

DEVICE_ML_MARKERS = ("tensorflow", "pytorch", "onnxruntime", "mediapipe", "mlkit")

SOURCE_EXTENSIONS = (".kt", ".java", ".xml", ".kts", ".toml")

# A release `.so` is hundreds of kilobytes; anything smaller means the
# copy failed or a debug stub slipped in.
MIN_LIBRARY_BYTES = 100_000


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def check_audio(errors: list[str]) -> None:
    text = read(AUDIO)
    for name, value in EXPECTED.items():
        pattern = rf"const val {name}:\s*(Int|Boolean)\s*=\s*([^\n]+)"
        match = re.search(pattern, text)
        if match is None:
            errors.append(f"AudioConfig.kt: missing {name}")
            continue
        literal = match.group(2).strip()
        if isinstance(value, bool):
            wanted = "true" if value else "false"
            if literal.lower() != wanted:
                errors.append(f"AudioConfig.kt: {name} must be {wanted}, found {literal}")
        else:
            found = literal.replace("_", "")
            if found != str(value):
                errors.append(f"AudioConfig.kt: {name} must be {value}, found {literal}")


def check_manifest(errors: list[str]) -> None:
    text = read(MANIFEST)
    if "android.permission.RECORD_AUDIO" not in text:
        errors.append("AndroidManifest.xml: missing RECORD_AUDIO")
    if "android.permission.INTERNET" in text:
        errors.append("AndroidManifest.xml: INTERNET must not be requested")
    if "android.permission.ACCESS_NETWORK_STATE" in text:
        errors.append("AndroidManifest.xml: network state must not be requested")


def check_dependencies(errors: list[str]) -> None:
    text = read(APP_BUILD) + read(ROOT_BUILD)
    lowered = text.lower()
    for marker in NETWORK_MARKERS:
        if marker in lowered:
            errors.append(f"build.gradle.kts: network or telemetry dependency {marker}")
    for marker in DEVICE_ML_MARKERS:
        if marker in lowered:
            errors.append(f"build.gradle.kts: ML runtime dependency {marker}")
    if "isMinifyEnabled = false" not in text:
        errors.append("build.gradle.kts: release minify setting must be explicit")


def check_toolchain(errors: list[str]) -> None:
    if not GRADLE_WRAPPER.is_file():
        errors.append("missing gradle-wrapper.properties")
    else:
        wrapper = read(GRADLE_WRAPPER)
        if "distributionUrl" not in wrapper:
            errors.append("gradle-wrapper.properties: no distributionUrl")
    if not CARGO_LOCK.is_file():
        errors.append("missing Cargo.lock")
    else:
        lock = read(CARGO_LOCK)
        if 'name = "engine-ffi"' not in lock:
            errors.append("Cargo.lock: engine-ffi is not locked")


def check_licences(errors: list[str]) -> None:
    # HC-8: Apache directories must not import GPL data. app-android is
    # GPL, so it may embed content; engine/ffi is Apache and must not.
    ffi = ROOT / "engine" / "ffi" / "src"
    for path in ffi.rglob("*.rs"):
        text = read(path)
        if "packs/" in text or "shanghainese" in text:
            errors.append(f"{path.relative_to(ROOT)}: Apache crate reads GPL pack data")
    licence = APP / "src" / "main" / "kotlin" / "org" / "polylect" / "app" / "MainActivity.kt"
    if not licence.is_file():
        errors.append("missing MainActivity.kt")


def check_libs(errors: list[str]) -> None:
    """The APK needs the native library per ABI; jars are not enough."""
    libs = APP / "src" / "main" / "jniLibs"
    if not libs.is_dir():
        errors.append("missing app/src/main/jniLibs (native engine not packaged)")
        return
    for abi in ("arm64-v8a", "x86_64"):
        so = libs / abi / "libengine_ffi.so"
        if not so.is_file():
            errors.append(f"missing jniLibs/{abi}/libengine_ffi.so")
        elif so.stat().st_size < MIN_LIBRARY_BYTES:
            errors.append(f"jniLibs/{abi}/libengine_ffi.so looks too small")


def check_content(errors: list[str]) -> None:
    if not FIXTURE.is_file():
        errors.append("missing engine/tests/fixtures/takes.tsv")
        return
    if not ASSET.is_file():
        errors.append("missing app/src/main/assets/takes.tsv")
        return
    if read(FIXTURE) != read(ASSET):
        errors.append("app asset takes.tsv is not the shared fixture")
    for asset, source, label in (
        (CONTENT, TUI_CONTENT, "content.tsv"),
        (TEMPLATES, TUI_TEMPLATES, "tone_templates.tsv"),
        (LESSONS, TUI_LESSONS, "lessons.tsv"),
        (ACTIVITIES, TUI_ACTIVITIES, "activities.tsv"),
    ):
        if not source.is_file():
            errors.append(f"missing app-tui/data/{label}")
        elif not asset.is_file():
            errors.append(f"missing app/src/main/assets/{label}")
        elif read(source) != read(asset):
            errors.append(f"app asset {label} is not the shared practice content")


def check_fastlane(errors: list[str]) -> None:
    if not FASTLANE.is_file():
        errors.append("missing fastlane full_description.txt")
    elif "上海话" not in read(FASTLANE):
        errors.append("fastlane description does not name the language")


def scan_sources(errors: list[str]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for path in APP.rglob("*"):
        if not path.is_file() or path.suffix not in SOURCE_EXTENSIONS:
            continue
        # Build output is not source; scanning it makes the check depend on
        # whatever the last build happened to leave behind.
        if "build" in path.relative_to(APP).parts:
            continue
        relative = str(path.relative_to(ROOT))
        counts[path.suffix] = counts.get(path.suffix, 0) + 1
        lowered = read(path).lower()
        for marker in NETWORK_MARKERS:
            if marker in lowered and path.name != "build.gradle.kts":
                errors.append(f"{relative}: network marker {marker}")
    return counts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="validate without writing")
    parser.add_argument(
        "--require-native",
        action="store_true",
        help="also require the cross-compiled jniLibs (release build only)",
    )
    args = parser.parse_args()
    errors: list[str] = []
    check_audio(errors)
    check_manifest(errors)
    check_dependencies(errors)
    check_toolchain(errors)
    check_licences(errors)
    check_content(errors)
    if args.require_native:
        # Binaries are not committed: F-Droid builds from source. A fresh
        # clone therefore has no jniLibs until build_android.py runs.
        check_libs(errors)
    check_fastlane(errors)
    counts = scan_sources(errors)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    print(f"ok: android packaging; sources {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
