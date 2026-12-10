"""Tests for spelling splitting (P04)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from scripts.ngli import parse_file
from scripts.spelling import (
    FINALS,
    UnclassifiedFinal,
    classify_spelling,
    split,
)


class TightThroatTest(unittest.TestCase):
    def test_digraph_initials_win_over_single_letters(self) -> None:
        for spelling, final in (("mh", "m"), ("nh", "n"), ("nk", "ng")):
            self.assertEqual(split(spelling).final, final)
        # Variants fold onto their base phoneme but must still win the
        # longest-match split; `lha` is l + ha, not lh + a with a lost `h`.
        self.assertEqual(split("lha").initial, "l")
        self.assertEqual(split("lha").final, "a")
        self.assertEqual(split("kna").initial, "gn")
        self.assertEqual(split("zha").initial, "zh")

    def test_standalone_nasals_are_syllabic(self) -> None:
        for spelling, final in (("mh", "m"), ("nh", "n"), ("nk", "ng")):
            syllable = split(spelling)
            self.assertTrue(syllable.syllabic_nasal)
            self.assertEqual(syllable.final, final)
        for spelling, final in (("m", "m"), ("n", "n"), ("ng", "ng")):
            syllable = split(spelling)
            self.assertTrue(syllable.syllabic_nasal)
            self.assertEqual(syllable.final, final)

    def test_nk_is_not_n_plus_k(self) -> None:
        # `nka` must not split as n + ka; the tight-throat nasal folds to ng.
        self.assertEqual(split("nka").initial, "ng")
        self.assertEqual(split("nka").final, "a")


class ZeroInitialTest(unittest.TestCase):
    def test_orthographic_variants_normalise_to_gh(self) -> None:
        for spelling, final in (("yi", "i"), ("yu", "iu"), ("wu", "u"), ("w", "u")):
            syllable = split(spelling)
            self.assertEqual(syllable.initial, "gh")
            self.assertEqual(syllable.final, final)
            self.assertTrue(syllable.zero_initial)
        self.assertEqual(split("y").final, "y")

    def test_bare_finals_are_zero_initial(self) -> None:
        # The wiki lists ∅ as its own initial; bare finals belong to it.
        for spelling in ("a", "i", "u", "iu", "er", "an"):
            syllable = split(spelling)
            self.assertEqual(syllable.initial, "∅")
            self.assertEqual(syllable.final, spelling)
            self.assertTrue(syllable.zero_initial)

    def test_y_alone_is_the_apical_final(self) -> None:
        self.assertEqual(split("y").final, "y")

    def test_tight_throat_nasals_normalise_to_their_base(self) -> None:
        for spelling, base in (("mh", "m"), ("nh", "n"), ("nk", "ng")):
            self.assertEqual(split(spelling).initial, base)
        self.assertEqual(split("lha").initial, "l")
        self.assertEqual(split("kna").initial, "gn")

    def test_prefixed_forms_keep_the_medial(self) -> None:
        self.assertEqual(split("yi").final, "i")
        self.assertEqual(split("yau").final, "iau")
        self.assertEqual(split("yaon").final, "iaon")
        self.assertEqual(split("yu").final, "iu")
        self.assertEqual(split("wua").final, "ua")


class ClassificationTest(unittest.TestCase):
    def test_unknown_final_raises_with_context(self) -> None:
        with self.assertRaises(UnclassifiedFinal) as ctx:
            split("jiaen")
        self.assertEqual(ctx.exception.spelling, "jiaen")

    def test_helper_returns_error_text(self) -> None:
        syllable, error = classify_spelling("jiaen")
        self.assertIsNone(syllable)
        assert error is not None
        self.assertIn("jiaen", error)

    def test_all_43_finals_are_supported_by_the_splitter(self) -> None:
        self.assertEqual(len(FINALS), 43)
        self.assertEqual(len(set(FINALS)), 43)
        # Every final is reachable: either bare or after the zero initial.
        for final in FINALS:
            self.assertIn(final, {split(final).final, split("gh" + final).final})


@unittest.skipUnless(os.environ.get("POLYLECT_REF"), "POLYLECT_REF not set")
class SpellingRealDataTest(unittest.TestCase):
    """Coverage of the pinned NGLI snapshot (2026.10.16)."""

    @staticmethod
    def _readings() -> list[str]:
        root = Path(os.environ["POLYLECT_REF"]).expanduser()
        dictionary = parse_file(root / "data" / "ngli-wugniu_zaonhe-2026.10.16.dict.yaml")
        return [entry.spelling for entry in dictionary.singles]

    def test_out_of_table_is_only_jiaen(self) -> None:
        out: dict[str, int] = {}
        for spelling in self._readings():
            try:
                split(spelling)
            except UnclassifiedFinal:
                out[spelling] = out.get(spelling, 0) + 1
        self.assertEqual(out, {"jiaen": 1})

    def test_all_43_finals_occur_in_live_data(self) -> None:
        finals = set()
        for spelling in self._readings():
            try:
                finals.add(split(spelling).final)
            except UnclassifiedFinal:
                continue
        self.assertEqual(set(FINALS) - finals, set())

    def test_syllabic_nasal_rows(self) -> None:
        counts: dict[str, int] = {}
        for spelling in self._readings():
            try:
                syllable = split(spelling)
            except UnclassifiedFinal:
                continue
            if syllable.syllabic_nasal:
                counts[spelling] = counts.get(spelling, 0) + 1
        self.assertEqual(counts["mh"], 4)
        self.assertEqual(counts["nh"], 2)
        self.assertEqual(counts["nk"], 1)

    def test_zero_initial_y_before_i_medial(self) -> None:
        self.assertEqual(split("yaon").final, "iaon")
        self.assertTrue(split("yaon").zero_initial)


if __name__ == "__main__":
    unittest.main()
