"""Tests de tone_map, clamp_gamma y LUT (sin Mutter)."""

from __future__ import annotations

import math
import unittest

from display_contrast.tone import (
    GAMMA_MAX,
    GAMMA_MIN,
    clamp_gamma,
    make_rgb_luts,
    tone_map,
)


class ClampGammaTests(unittest.TestCase):
    def test_zero_and_negative_clamp_to_min(self) -> None:
        self.assertEqual(clamp_gamma(0), GAMMA_MIN)
        self.assertEqual(clamp_gamma(-1), GAMMA_MIN)
        self.assertEqual(clamp_gamma(-0.5), GAMMA_MIN)

    def test_too_high_clamps_to_max(self) -> None:
        self.assertEqual(clamp_gamma(99), GAMMA_MAX)

    def test_invalid_and_nan_default_to_one(self) -> None:
        self.assertEqual(clamp_gamma("nope"), 1.0)  # type: ignore[arg-type]
        self.assertEqual(clamp_gamma(float("nan")), 1.0)

    def test_in_range_passthrough(self) -> None:
        self.assertEqual(clamp_gamma(1.0), 1.0)
        self.assertEqual(clamp_gamma(0.51), 0.51)


class ToneMapTests(unittest.TestCase):
    def test_identity(self) -> None:
        for x in (0.0, 0.25, 0.5, 0.75, 1.0):
            self.assertAlmostEqual(tone_map(x, 1.0, 1.0, 0.0), x, places=6)

    def test_gamma_zero_does_not_raise(self) -> None:
        y = tone_map(0.5, 1.0, 0.0, 0.0)
        self.assertGreaterEqual(y, 0.0)
        self.assertLessEqual(y, 1.0)
        self.assertTrue(math.isfinite(y))

    def test_gamma_negative_does_not_raise(self) -> None:
        y = tone_map(0.25, 1.0, -2.0, 0.0)
        self.assertGreaterEqual(y, 0.0)
        self.assertLessEqual(y, 1.0)
        self.assertTrue(math.isfinite(y))

    def test_output_clamped(self) -> None:
        self.assertEqual(tone_map(0.0, 3.0, 1.0, -1.0), 0.0)
        self.assertEqual(tone_map(1.0, 3.0, 1.0, 1.0), 1.0)


class LutTests(unittest.TestCase):
    def test_make_rgb_luts_size_and_range(self) -> None:
        red, green, blue = make_rgb_luts(16, 1.0, 1.0, 0.0, 1.0)
        self.assertEqual(len(red), 16)
        self.assertEqual(len(green), 16)
        self.assertEqual(len(blue), 16)
        for channel in (red, green, blue):
            for sample in channel:
                self.assertGreaterEqual(int(sample), 0)
                self.assertLessEqual(int(sample), 65535)

    def test_make_rgb_luts_gamma_zero(self) -> None:
        red, _g, _b = make_rgb_luts(8, 1.0, 0.0, 0.0, 1.0)
        self.assertEqual(len(red), 8)


if __name__ == "__main__":
    unittest.main()
