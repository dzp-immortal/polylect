#!/usr/bin/env python3
"""Regenerate the vendored UniFFI Kotlin binding (T26).

The generated file is committed so a build never needs a generator run.
Regenerating is a maintainer step: run it after changing the FFI
surface, then commit the diff.

Run from the repository root:

    python3 scripts/generate_bindings.py --check
    python3 scripts/generate_bindings.py
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "app-android" / "app" / "src" / "main" / "kotlin" / "uniffi" / "engine_ffi"
BINARY = ROOT / "target" / "debug" / "engine-ffi-bindgen"
LIBRARY = ROOT / "target" / "debug" / "libengine_ffi.so"


def build() -> None:
    result = subprocess.run(
        ["cargo", "build", "-p", "engine-ffi", "--bins", "--lib"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        tail = result.stderr.strip().splitlines()
        print("error: cargo build failed", file=sys.stderr)
        if tail:
            print(tail[-1], file=sys.stderr)
        raise SystemExit(1)


def generate() -> str:
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run(
            [
                str(BINARY),
                "generate",
                "--language",
                "kotlin",
                "--out-dir",
                directory,
                "--library",
                str(LIBRARY),
                "--no-format",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print("error: bindgen failed", file=sys.stderr)
            print(result.stderr.strip(), file=sys.stderr)
            raise SystemExit(1)
        produced = Path(directory) / "uniffi" / "engine_ffi" / "engine_ffi.kt"
        if not produced.is_file():
            print("error: bindgen produced no Kotlin file", file=sys.stderr)
            raise SystemExit(1)
        return produced.read_text(encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    build()
    text = generate()
    target = OUT / "engine_ffi.kt"
    if args.check:
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if current != text:
            print(
                "error: vendored binding is stale; run scripts/generate_bindings.py",
                file=sys.stderr,
            )
            return 1
        print("ok: vendored binding is current")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
