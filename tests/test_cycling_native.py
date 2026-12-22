from dataclasses import replace
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np

import compute_native
import cycling_native
import long_cycle_ce as half
from long_cycle_ce_ranges import suggest_points


@skipUnless(compute_native._library() is not None, "Rust library not built")
class CyclingParity(TestCase):
    def test_decline_with_gaps_noise_and_sparse_numbers(self):
        rng = np.random.default_rng(1208)
        for _ in range(120):
            x = np.arange(1, 201)
            y = 97 + rng.normal(0, .5, 200) - np.maximum(0, x-rng.integers(20, 175))*.85
            y[rng.choice(200, 10, replace=False)] = 110
            points = [(int(i), float(v)) for i, v in zip(x, y) if rng.random() > .1]
            points.append((100_000_000, 45.))
            self.assertIsNotNone(cycling_native.decline(points))
            for best in (False, True):
                actual = suggest_points(points, best=best)
                with patch.object(cycling_native, "bind", return_value=None):
                    self.assertEqual(actual, suggest_points(points, best=best))

    def test_formal_counts_complete_only(self):
        for ids in ((2, 5, 7, 11), (2, 5, 7, 7), (2, 5, None, 2), (2, 5, 7, 2**65)):
            cycles = tuple(half.Cycle(i, 1, 2, 1., 1., ce, "")
                           for i, ce in zip(ids, (None, 100., None, 0.)))
            sample = half.CESample(Path("sample"), cycles, None, "", None, None, None, "")
            for skip in range(3):
                actual = half.formal_cycles(sample, skip)
                with patch.object(cycling_native, "bind", return_value=None):
                    self.assertEqual(actual, half.formal_cycles(sample, skip))
            with self.assertRaises(half.CEError):
                half.formal_cycles(sample, 3)

    def test_voltage_current_and_capacity_boundaries(self):
        a = half._ProgramStep(1, 2, 1., 100., None, None, None)
        b = half._ProgramStep(2, 1, 1., None, 1., None, None)
        loops = (half._Loop(1, 2, 10, a, b),)
        dep = half._Step(1, 1, 1, "CC_DChg", -1., 1., 99., 0., "")
        strip = half._Step(2, 2, 1, "CC_Chg", 1., 1.01, 80., .98, "")
        pairs = [(dep, strip), (dep, None), (None, strip)]
        for key, value in (("current_ma", -1.04), ("duration_s", 98.9999),
                           ("capacity_mah", 0.), ("issue", "missing")):
            pairs.append((replace(dep, **{key: value}), strip))
        for key, value in (("last_voltage_v", .9799), ("capacity_mah", 0.),
                           ("capacity_mah", -.1), ("program", 3)):
            pairs.append((dep, replace(strip, **{key: value})))
        lookup = {1: a, 2: b}
        self.assertEqual(cycling_native.efficiencies(pairs, lookup, loops)[0], 101.)
        self.assertEqual(list(half._checked_pairs(pairs, lookup, loops)),
                         [half._cycle(d, s, lookup, loops) for d, s in pairs])
