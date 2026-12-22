import tempfile
import unittest
from pathlib import Path
from struct import pack

import numpy as np

from symmetric_cycling import SymmetricTrace, _ndax_elapsed, read_symmetric, symmetric_plot_axes
from plot_limits import PlotLimits
from symmetric_polarization import HalfStep, analyze_steps, polarization_results


class SymmetricCyclingTests(unittest.TestCase):
    def test_paired_plateaus_exclude_edges_and_flag_persistent_collapse(self):
        values = [10] * 5 + [2] * 3 + [20] * 5
        steps, samples = [], []
        for number, plateau in enumerate(values):
            stage = 0 if number < 8 else 2
            for direction, sign in ((2, -1), (3, 1)):
                lo = len(samples)
                steps.append(HalfStep(lo, lo + 9, direction, stage + direction,
                                      .5 + stage, True))
                samples.extend([500, 500, *([sign * plateau] * 5), -500, -500])
        idx = np.arange(len(samples))
        cycles, skipped = analyze_steps(steps, idx, idx / 3600, np.array(samples))
        self.assertEqual(skipped, 0)
        self.assertEqual([c.polarization_mv for c in cycles], values)
        stages, alerts = polarization_results(cycles)
        self.assertEqual([row[:4] for row in stages], [(1, 1, 8, 8), (2, 9, 13, 5)])
        self.assertEqual([(row[1], row[3]) for row in alerts], [(6, "Low")])
        self.assertFalse(polarization_results(cycles[:6] + cycles[7:])[1])

    def test_skipped_pair_does_not_create_or_split_polarization_stages(self):
        steps, samples = [], []
        for program, current, count in ((3, 1.0, 3), (1, .5, 9), (3, 1.0, 3),
                                        (1, .5, 9), (3, 1.0, 9)):
            for offset, direction in enumerate((2, 3)):
                lo = len(samples)
                steps.append(HalfStep(lo, lo + count, direction, program + offset, current, True))
                samples.extend([10 if offset == 0 else -10] * count)
        time = np.arange(len(samples), dtype=float)
        cycles, skipped = analyze_steps(steps, time, time / 3600, np.asarray(samples))
        self.assertEqual(skipped, 2)
        self.assertEqual([(c.number, c.stage) for c in cycles], [(2, 1), (4, 1), (5, 2)])
        self.assertEqual([row[:4] for row in polarization_results(cycles)[0]],
                         [(1, 2, 4, 2), (2, 5, 5, 1)])

    def test_axes_cover_the_longest_trace_and_preserve_explicit_ranges(self):
        def trace(duration, peak):
            return SymmetricTrace(Path("sample.cex"), np.array([0., duration]),
                                  np.array([-peak, peak / 2]), 0, False, 0, 0)

        traces = (trace(2609.4, 5), trace(2941.75, 26))
        self.assertEqual(symmetric_plot_axes(traces), ((0, 3000, 500), (-100, 100, 50)))
        self.assertEqual(symmetric_plot_axes((trace(4176.58, 120),)),
                         ((0, 4200, 600), (-150, 150, 50)))
        x, y = symmetric_plot_axes((trace(310, 211),))
        self.assertGreaterEqual(x[1], 310)
        self.assertLessEqual(y[0], -211)
        self.assertEqual(y[0], -y[1])
        limits = PlotLimits(x=(50., 70.), y=(-20., 20.))
        x, y = symmetric_plot_axes(traces, limits)
        self.assertEqual(x[:2], limits.x)
        self.assertEqual(y[:2], limits.y)

    def test_ndax_elapsed_tracks_recorded_charge_and_rest_timers(self):
        steps = np.array([6, 6, 6, 7, 7, 8, 8])
        timers = np.array([270, 300, 419.6, 0, 120, 2, 30])
        np.testing.assert_allclose(_ndax_elapsed(steps, timers),
                                   [270, 300, 419.6, 419.6, 539.6, 541.6, 569.6])

    def test_cut_direct_and_preplated_land_runs(self):
        for preplated in (False, True):
            with self.subTest(preplated=preplated), tempfile.TemporaryDirectory() as folder:
                payload = bytearray(64)
                payload[:8] = bytes.fromhex("10 11 09 88 01 00 04 00")
                payload[24:28] = bytes.fromhex("05 e0 0a c0")

                def step(mode, clock, voltage):
                    payload.extend(pack("<IIII", 0xFFFFCCCC, 0x22, mode, 0))
                    payload.extend(pack("<Ihhff", clock, voltage, 0, 0, 0))
                    payload.extend(bytes(16))
                    payload.extend(pack("<Ihhff", clock + 50, voltage, 0, 0, 0))

                step(0x70, 10, 500)
                if preplated:
                    step(2, 200, -100)
                step(2, 800, -322)
                step(0x70, 900, 0)
                step(3, 1000, 322)
                source = Path(folder) / "sample.cex"
                source.write_bytes(payload)
                result = read_symmetric(source)
                self.assertEqual(result.removed_preplating, preplated)
                self.assertEqual(result.time_h[0], 0)
                self.assertAlmostEqual(result.removed_hours, 7.9 / 3600)
                self.assertEqual(result.omitted_rows, 3)
                self.assertEqual(np.count_nonzero(result.voltage_mv == 0), 2)
                self.assertAlmostEqual(result.voltage_mv[0], -322 * 5000 / 32256)
                self.assertTrue(np.all(np.diff(result.time_h) >= 0))
