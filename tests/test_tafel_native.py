"""Differential tests against the original NumPy solver and project tolerances."""
from dataclasses import astuple
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

import compute_native as native
import tafel_analyzer as ta


@unittest.skipUnless(native._library() is not None, "Rust DLL unavailable")
class NativeTafel(unittest.TestCase):
    def test_reference_sample(self):
        data = ta.load_chi_file(Path(__file__).resolve().parents[1] / "samples/synthetic_chi_case1.txt")
        with patch.object(np, "polyfit", side_effect=AssertionError("unexpected fallback")):
            result = ta.analyse_tafel(data, 1.13)
            self.assertAlmostEqual(result.j0_ma_cm2, 0.7293781070910785, places=11)
            self.assertEqual(ta.automatic_tafel_ranges(data, 1.13), ((-.07, -.01), (.01, .07)))
        self.assertIsNotNone(native.intersection(result.cathodic, result.anodic))

    def test_scans_and_projects(self):
        rng = np.random.default_rng(42)
        for n in (23, 101, 1001):
            x = np.linspace(-.1, .1, n)
            j = np.where(x < 0, -11*x, 9*x) - .17 + rng.normal(0, .0005, n)
            for polarity in (-1, 1):
                scan = ta.ParsedData(x[::-1], (polarity*np.where(x < 0, -1, 1)*10**j/1000)[::-1], "scan")
                limits = ta.automatic_tafel_ranges(scan, 1.5)
                actual = ta.analyse_tafel(scan, 1.5, *limits)
                with patch.object(native, "bind", return_value=None):
                    self.assertEqual(limits, ta.automatic_tafel_ranges(scan, 1.5))
                    ref = ta.analyse_tafel(scan, 1.5, *limits)
                for a, b in zip((actual.cathodic, actual.anodic), (ref.cathodic, ref.anodic)):
                    np.testing.assert_allclose(astuple(a), astuple(b), rtol=2e-10, atol=1e-12)
                np.testing.assert_allclose(astuple(actual)[2:5], astuple(ref)[2:5], rtol=2e-10, atol=1e-12)
                np.testing.assert_array_equal(actual.log_current_density, ref.log_current_density)

    def test_unstable_input_and_threshold(self):
        x = np.arange(5, dtype=float)
        self.assertIsNone(native.fit(x, x, 0, 1, 1))
        self.assertIsNone(native.fit(x, x, 0, 4, -1))
        self.assertIsNone(native.fit(x, np.ones_like(x), 0, 4, 1))
        self.assertIsNone(native.fit(x*1e-12, x, 0, 1, 1))
        # Residual is orthogonal to x and the constant, with SSE/SST = .02.
        y = x + np.array([1., -2., 1., 0., 0.])*np.sqrt(10/49/6)
        self.assertIsNone(native.candidate(x, y, x>=0, x, np.arange(5), 5, 1))
