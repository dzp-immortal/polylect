"""Tests for the broad-sandhi table (P06)."""

from __future__ import annotations

import unittest

from scripts.sandhi import LENGTHS, TONE5, SandhiError, broad_sandhi, tone5_to_shape


class TotalityTest(unittest.TestCase):
    def test_all_twenty_cells_are_non_empty(self) -> None:
        for tone in TONE5:
            for n in LENGTHS:
                cell = broad_sandhi(tone, n)
                self.assertTrue(cell.curves, (tone, n))

    def test_curve_length_matches_syllable_count(self) -> None:
        for tone in TONE5:
            for n in LENGTHS:
                for curve in broad_sandhi(tone, n).curves:
                    self.assertEqual(curve.length, n, (tone, n))

    def test_single_syllable_is_rejected(self) -> None:
        with self.assertRaises(SandhiError):
            broad_sandhi("YinPing", 1)

    def test_unknown_tone_is_rejected(self) -> None:
        with self.assertRaises(SandhiError):
            broad_sandhi("MiddlePing", 2)


class CellContentTest(unittest.TestCase):
    def test_yinping_curves(self) -> None:
        self.assertEqual(broad_sandhi("YinPing", 2).curves[0].as_lists(), [[5, 5], [2, 1]])
        self.assertEqual(
            broad_sandhi("YinPing", 4).curves[0].as_lists(),
            [[5, 5], [3, 3], [3, 3], [2, 1]],
        )

    def test_yinqu_and_yinru_share_shape(self) -> None:
        for n in LENGTHS:
            qu = [curve.as_lists() for curve in broad_sandhi("YinQu", n).curves]
            ru = [curve.as_lists() for curve in broad_sandhi("YinRu", n).curves]
            self.assertEqual(qu, ru)

    def test_yangru_four_has_two_variants_and_unresolved(self) -> None:
        cell = broad_sandhi("YangRu", 4)
        self.assertEqual(len(cell.curves), 2)
        self.assertAlmostEqual(sum(curve.weight for curve in cell.curves), 0.82)
        self.assertAlmostEqual(cell.unresolved, 0.18)
        self.assertAlmostEqual(sum(curve.weight for curve in cell.curves) + cell.unresolved, 1.0)
        self.assertEqual(cell.curves[0].as_lists(), [[1, 1], [2, 2], [2, 2], [2, 3]])
        self.assertEqual(cell.curves[1].as_lists(), [[2, 2], [5, 5], [3, 3], [2, 1]])

    def test_yangru_five_follows_yangqu(self) -> None:
        ru = broad_sandhi("YangRu", 5).curves[0].as_lists()
        qu = broad_sandhi("YangQu", 5).curves[0].as_lists()
        self.assertEqual(ru, qu)
        self.assertEqual(ru, [[2, 2], [5, 5], [3, 3], [3, 3], [2, 1]])

    def test_only_yangru_four_is_multi_variant(self) -> None:
        for tone in TONE5:
            for n in LENGTHS:
                cell = broad_sandhi(tone, n)
                if (tone, n) == ("YangRu", 4):
                    self.assertEqual(len(cell.curves), 2)
                else:
                    self.assertEqual(len(cell.curves), 1, (tone, n))
                    self.assertEqual(cell.unresolved, 0.0)

    def test_every_curve_uses_the_sandhi_domain(self) -> None:
        allowed = {55, 33, 44, 22, 21, 11, 23}
        for tone in TONE5:
            for n in LENGTHS:
                for curve in broad_sandhi(tone, n).curves:
                    for start, end in curve.points:
                        self.assertIn(start * 10 + end, allowed, (tone, n))

    def test_curves_have_provenance(self) -> None:
        for tone in TONE5:
            for n in LENGTHS:
                for curve in broad_sandhi(tone, n).curves:
                    self.assertTrue(curve.provenance)


class ShapeMappingTest(unittest.TestCase):
    def test_mapping_is_many_to_one(self) -> None:
        mapping = tone5_to_shape()
        self.assertEqual(set(mapping), set(TONE5))
        self.assertEqual(mapping["YinQu"], mapping["YinRu"])
        self.assertEqual(len(set(mapping.values())), 4)


if __name__ == "__main__":
    unittest.main()
