"""Tests for the Guangyun parser and tone merge (P03)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from typing import ClassVar

from scripts.qieyun import (
    GuangyunError,
    Reading,
    classify,
    parse_file,
    parse_rows,
    to_tone5,
    tone8_by_hanzi,
)

_SAMPLE_ROWS = [
    {"廣韻字頭(覈校後)": "東", "聲紐": "端", "聲調": "平"},
    {"廣韻字頭(覈校後)": "同", "聲紐": "定", "聲調": "平"},
    {"廣韻字頭(覈校後)": "董", "聲紐": "端", "聲調": "上"},
    {"廣韻字頭(覈校後)": "動", "聲紐": "定", "聲調": "上"},
    {"廣韻字頭(覈校後)": "送", "聲紐": "心", "聲調": "去"},
    {"廣韻字頭(覈校後)": "洞", "聲紐": "定", "聲調": "去"},
    {"廣韻字頭(覈校後)": "篤", "聲紐": "端", "聲調": "入"},
    {"廣韻字頭(覈校後)": "獨", "聲紐": "定", "聲調": "入"},
    {"廣韻字頭(覈校後)": "曲", "聲紐": "溪", "聲調": "入"},
    {"廣韻字頭(覈校後)": "", "聲紐": "端", "聲調": "平"},
    {"廣韻字頭(覈校後)": "怪", "聲紐": "不存在", "聲調": "平"},
]


class ClassifyTest(unittest.TestCase):
    def test_voiceless_goes_yin(self) -> None:
        self.assertEqual(classify("端", "平"), "陰平")
        self.assertEqual(classify("溪", "入"), "陰入")

    def test_voiced_goes_yang(self) -> None:
        self.assertEqual(classify("定", "平"), "陽平")
        self.assertEqual(classify("明", "去"), "陽去")

    def test_unknown_inputs_raise(self) -> None:
        with self.assertRaises(GuangyunError):
            classify("端", "上上")
        with self.assertRaises(GuangyunError):
            classify("𠀀", "平")

    def test_to_tone5_merge(self) -> None:
        self.assertEqual(to_tone5("陰上"), "陰去")
        self.assertEqual(to_tone5("陽平"), "陽去")
        self.assertEqual(to_tone5("陽上"), "陽去")
        self.assertEqual(to_tone5("陰平"), "陰平")
        self.assertEqual(to_tone5("陽去"), "陽去")
        self.assertEqual(to_tone5("陰入"), "陰入")
        self.assertEqual(to_tone5("陽入"), "陽入")
        with self.assertRaises(GuangyunError):
            to_tone5("中平")


class ParseRowsTest(unittest.TestCase):
    def test_readings_and_skips(self) -> None:
        readings, skipped = parse_rows(_SAMPLE_ROWS)
        self.assertEqual(skipped, 2)
        self.assertEqual(readings[0], Reading("東", "端", "平", "陰平"))
        by_hanzi = tone8_by_hanzi(readings)
        self.assertEqual(by_hanzi["曲"], frozenset({"陰入"}))

    def test_multiple_readings_accumulate(self) -> None:
        rows = [
            {"廣韻字頭(覈校後)": "行", "聲紐": "匣", "聲調": "平"},
            {"廣韻字頭(覈校後)": "行", "聲紐": "匣", "聲調": "去"},
        ]
        readings, _ = parse_rows(rows)
        self.assertEqual(tone8_by_hanzi(readings)["行"], frozenset({"陽平", "陽去"}))


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class GuangyunRealDataTest(unittest.TestCase):
    """Counts and cross-validation pinned to the 2026-12-10 snapshot."""

    root: ClassVar[Path]
    readings: ClassVar[tuple[Reading, ...]]
    skipped: ClassVar[int]
    by_hanzi: ClassVar[dict[str, frozenset[str]]]

    @classmethod
    def setUpClass(cls) -> None:
        root = Path(os.environ["POLYLECT_REF"]).expanduser()
        cls.root = root
        cls.readings, cls.skipped = parse_file(root / "data" / "guangyun-20170209.csv")
        cls.by_hanzi = tone8_by_hanzi(cls.readings)

    def test_row_and_character_counts(self) -> None:
        self.assertEqual(len(self.readings), 25_333)
        self.assertEqual(len(self.by_hanzi), 19_499)
        self.assertEqual(self.skipped, 0)

    def test_merge_matches_qieyun_zaonhe(self) -> None:
        """Set-intersection agreement with the merged five-tone dictionary."""
        # qieyun_zaonhe rows are `hanzi<TAB>spelling<TAB>class`; the class is a digit.
        expected: dict[str, set[str]] = {}
        source = self.root / "data" / "qieyun_zaonhe.dict.yaml"
        in_body = False
        for raw in source.read_text(encoding="utf-8").splitlines():
            if not in_body:
                in_body = raw.strip() == "..."
                continue
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            fields = raw.split("\t")
            if len(fields) < 2 or not fields[1].strip():  # noqa: PLR2004 - fields are (hanzi, spelling)
                continue
            digit = fields[1].strip()[-1]
            expected.setdefault(fields[0], set()).add(digit)

        digit_to_tone5 = {"1": "陰平", "5": "陰去", "6": "陽去", "7": "陰入", "8": "陽入"}
        agree = total = 0
        for hanzi, tones5 in expected.items():
            tones8 = self.by_hanzi.get(hanzi)
            if not tones8:
                continue
            total += 1
            merged = {to_tone5(tone) for tone in tones8}
            if any(digit_to_tone5[digit] in merged for digit in tones5 if digit in digit_to_tone5):
                agree += 1
        self.assertEqual((agree, total), (19_484, 19_497))


if __name__ == "__main__":
    unittest.main()
