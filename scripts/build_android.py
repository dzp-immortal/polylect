#!/usr/bin/env python3
"""Cross-compile the FFI library for Android (T28).

Builds `libengine_ffi.so` for each ABI with `cargo ndk` and copies it to
`app-android/app/src/main/jniLibs/<abi>/`, which is what the APK packages.
The script fails loudly when the toolchain is missing; it never falls back
to a host build, because a host `.so` inside an APK is a runtime crash.

Run from the repository root:

    python3 scripts/build_android.py --check-toolchain
    python3 scripts/build_android.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JNI_LIBS = ROOT / "app-android" / "app" / "src" / "main" / "jniLibs"
ABIS = ("arm64-v8a", "x86_64")
CRATE = "engine-ffi"
LIB = "libengine_ffi.so"


def tool(name: str, extra: list[str] | None = None) -> str | None:
    path = shutil.which(name, path=os.environ.get("PATH"))
    if path:
        return path
    for directory in extra or []:
        candidate = Path(directory) / name
        if candidate.is_file():
            return str(candidate)
    return None


def find_tools() -> tuple[str, str, str]:
    cargo = tool("cargo", ["/tmp/opencode/cargo/bin"])
    ndk_root = os.environ.get("ANDROID_NDK_HOME") or os.environ.get("ANDROID_NDK_ROOT")
    if cargo is None:
        raise SystemExit("error: cargo not found; set PATH to a Rust toolchain")
    if ndk_root is None:
        sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        if sdk:
            ndk_dir = Path(sdk) / "ndk"
            candidates = sorted(ndk_dir.glob("*/")) if ndk_dir.is_dir() else []
            if candidates:
                ndk_root = str(candidates[-1])
    if ndk_root is None or not Path(ndk_root).is_dir():
        raise SystemExit("error: ANDROID_NDK_HOME is not set and no NDK was found")
    cargo_ndk = tool("cargo-ndk", ["/tmp/opencode/cargo-tools/bin"])
    if cargo_ndk is None:
        raise SystemExit(
            "error: cargo-ndk not installed; install it with `cargo install cargo-ndk`"
        )
    return cargo, ndk_root, cargo_ndk


def check_targets(cargo: str) -> list[str]:
    output = subprocess.run(
        [cargo, "ndk", "--version"], capture_output=True, text=True, check=False
    )
    if output.returncode != 0:
        return [output.stderr.strip() or "cargo-ndk is not runnable"]
    installed = subprocess.run(
        ["rustc", "--print", "target-list"], capture_output=True, text=True, check=False
    )
    if installed.returncode != 0:
        return ["rustc cannot list targets"]
    sysroot = subprocess.run(
        ["rustc", "--print", "sysroot"], capture_output=True, text=True, check=False
    ).stdout.strip()
    missing = []
    for target in ("aarch64-linux-android", "x86_64-linux-android"):
        if not (Path(sysroot) / "lib" / "rustlib" / target).is_dir():
            missing.append(target)
    return missing


def build() -> int:
    cargo, ndk_root, _ = find_tools()
    os.environ["ANDROID_NDK_HOME"] = ndk_root
    os.environ["ANDROID_NDK_ROOT"] = ndk_root
    environment = dict(os.environ)
    result = subprocess.run(
        [
            cargo,
            "ndk",
            "-t",
            "arm64-v8a",
            "-t",
            "x86_64",
            "-o",
            str(JNI_LIBS),
            "build",
            "--release",
            "-p",
            CRATE,
        ],
        cwd=ROOT,
        env=environment,
        check=False,
    )
    if result.returncode != 0:
        print("error: cargo ndk failed", file=sys.stderr)
        return result.returncode
    for abi in ABIS:
        so = JNI_LIBS / abi / LIB
        if not so.is_file():
            print(f"error: {so.relative_to(ROOT)} was not produced", file=sys.stderr)
            return 1
        print(f"built {so.relative_to(ROOT)} ({so.stat().st_size} bytes)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-toolchain", action="store_true")
    args = parser.parse_args()
    if args.check_toolchain:
        cargo, ndk_root, _ = find_tools()
        missing = check_targets(cargo)
        if missing:
            for target in missing:
                print(f"error: rust target not installed: {target}", file=sys.stderr)
            return 1
        print(f"ok: cargo ndk with NDK {ndk_root}")
        return 0
    return build()


if __name__ == "__main__":
    raise SystemExit(main())
