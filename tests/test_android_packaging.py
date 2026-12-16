"""Android packaging contract tests (T28)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "app-android"
APP = ANDROID / "app"
AUDIO = APP / "src" / "main" / "kotlin" / "org" / "polylect" / "app" / "AudioConfig.kt"
MANIFEST = APP / "src" / "main" / "AndroidManifest.xml"
APP_BUILD = APP / "build.gradle.kts"
FIXTURE = ROOT / "engine" / "tests" / "fixtures" / "takes.tsv"
CONTENT = APP / "src" / "main" / "assets" / "content.tsv"
TEMPLATES = APP / "src" / "main" / "assets" / "tone_templates.tsv"
LESSONS = APP / "src" / "main" / "assets" / "lessons.tsv"
ACTIVITIES = APP / "src" / "main" / "assets" / "activities.tsv"
TUI_CONTENT = ROOT / "app-tui" / "data" / "content.tsv"
TUI_TEMPLATES = ROOT / "app-tui" / "data" / "tone_templates.tsv"
TUI_LESSONS = ROOT / "app-tui" / "data" / "lessons.tsv"
TUI_ACTIVITIES = ROOT / "app-tui" / "data" / "activities.tsv"
CONTENT_COLUMNS = 9


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def constant(name: str) -> str:
    text = read(AUDIO)
    match = re.search(rf"const val {name}:\s*\w+\s*=\s*([^\n]+)", text)
    assert match is not None, name
    return match.group(1).strip()


class AudioConfigTest(unittest.TestCase):
    def test_source_is_voice_recognition(self) -> None:
        # MediaRecorder.AudioSource.VOICE_RECOGNITION == 6
        self.assertEqual(constant("AUDIO_SOURCE"), "6")

    def test_rate_channel_and_encoding(self) -> None:
        self.assertEqual(constant("SAMPLE_RATE").replace("_", ""), "48000")
        self.assertEqual(constant("CHANNEL_COUNT"), "1")
        self.assertEqual(constant("ENCODING"), "2")

    def test_effects_are_explicitly_off(self) -> None:
        self.assertEqual(constant("AGC"), "false")
        self.assertEqual(constant("NOISE_SUPPRESSOR"), "false")
        self.assertEqual(constant("ECHO_CANCELLER"), "false")


class ManifestTest(unittest.TestCase):
    def test_requests_only_the_microphone(self) -> None:
        text = read(MANIFEST)
        permissions = re.findall(r'android:name="(android\.permission\.[A-Z_]+)"', text)
        self.assertEqual(permissions, ["android.permission.RECORD_AUDIO"])

    def test_no_backup(self) -> None:
        text = read(MANIFEST)
        self.assertIn('android:allowBackup="false"', text)


class BuildTest(unittest.TestCase):
    def test_no_network_or_ml_dependencies(self) -> None:
        text = read(APP_BUILD).lower()
        for marker in ("okhttp", "retrofit", "ktor", "firebase", "crashlytics", "sentry"):
            self.assertNotIn(marker, text)
        for marker in ("tensorflow", "onnxruntime", "pytorch", "mediapipe", "mlkit"):
            self.assertNotIn(marker, text)

    def test_packaged_abis_are_pinned(self) -> None:
        text = read(APP_BUILD)
        self.assertIn("arm64-v8a", text)
        self.assertIn("x86_64", text)

    def test_release_minify_is_explicit(self) -> None:
        text = read(APP_BUILD)
        self.assertIn("isMinifyEnabled = true", text)
        self.assertIn('create("preview")', text)
        self.assertNotIn("ui-tooling", text)


class ContentTest(unittest.TestCase):
    def test_fixture_is_not_shipped_as_a_main_asset(self) -> None:
        self.assertTrue(FIXTURE.is_file())
        self.assertFalse((APP / "src" / "main" / "assets" / "takes.tsv").exists())

    def test_practice_content_matches_the_tui(self) -> None:
        self.assertEqual(read(TUI_CONTENT), read(CONTENT))
        self.assertEqual(read(TUI_TEMPLATES), read(TEMPLATES))

    def test_learning_content_matches_the_tui(self) -> None:
        self.assertEqual(read(TUI_LESSONS), read(LESSONS))
        self.assertEqual(read(TUI_ACTIVITIES), read(ACTIVITIES))

    def test_practice_content_is_real_scenario_items(self) -> None:
        rows = [
            line.split("\t")
            for line in read(CONTENT).splitlines()
            if line and not line.startswith("id\t")
        ]
        self.assertGreater(len(rows), 100)
        self.assertTrue(all(len(row) == CONTENT_COLUMNS for row in rows))
        self.assertTrue(all(row[1] for row in rows), "every item has a hanzi target")
        self.assertEqual(len({row[5] for row in rows}), 1, "content is single-syllable")
        scenarios = {row[8] for row in rows}
        self.assertEqual(scenarios, {f"sc000{i}" for i in range(1, 7)})

    def test_fixture_has_the_cross_platform_rows(self) -> None:
        rows = [line for line in read(FIXTURE).splitlines() if line and not line.startswith("id\t")]
        self.assertGreaterEqual(len(rows), 8)
        for row in rows:
            columns = row.split("\t")
            self.assertEqual(len(columns), 10)
            self.assertEqual(len(columns[9]) % 4, 0, "PCM hex must be whole samples")


class FfiSurfaceTest(unittest.TestCase):
    def test_bindings_are_vendored_not_generated_at_build_time(self) -> None:
        bindings = (
            APP / "src" / "main" / "kotlin" / "uniffi" / "engine_ffi" / "engine_ffi.kt"
        )
        self.assertTrue(bindings.is_file())
        text = read(bindings)
        self.assertIn("package uniffi.engine_ffi", text)
        for function in (
            "calibrate",
            "gate",
            "measure",
            "verdict",
            "contentVersion",
            "diagnosisCodes",
        ):
            self.assertIn(f"fun `{function}`", text)

    def test_replay_test_uses_a_host_build(self) -> None:
        # `x86_64-linux-android` links against bionic; JNA on the host JVM
        # cannot load it. The replay test must point at a host build.
        workflow = read(ROOT / ".github" / "workflows" / "ci.yml")
        self.assertNotIn("x86_64-linux-android/release/libengine_ffi.so", workflow)
        self.assertIn("cargo build -p engine-ffi", workflow)

    def test_ffi_crate_is_apache_and_has_no_content(self) -> None:
        ffi = ROOT / "engine" / "ffi" / "Cargo.toml"
        self.assertIn('license = "Apache-2.0"', read(ffi))
        for path in (ROOT / "engine" / "ffi" / "src").rglob("*.rs"):
            text = read(path)
            self.assertNotIn("packs/", text, path.name)


if __name__ == "__main__":
    unittest.main()
