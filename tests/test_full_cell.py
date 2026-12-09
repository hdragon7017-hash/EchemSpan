import unittest
from dataclasses import replace
from pathlib import Path

from full_cell import FullCycle, FullSample, _Branch, _pair, full_points
from full_cell_plot import SamplePlot, metric_rows, rate_stage_markers, select_curves
from full_cell_profiles import choose_profiles, specific_capacity
from cycle_profiles import VoltageBranch


class FullCellTests(unittest.TestCase):
    def test_metrics_exclude_formation_and_incomplete_discharge(self):
        cycles = tuple(FullCycle(n, 2, capacity, current, program) for n, (capacity, current, program)
                       in enumerate(((1.5, .1, 2), (1.0, .5, 4), (.9, .5, 6), (.7, 1, 8),
                                     (.8, .5, 10), (None, .5, 10)), 1))
        sample = SamplePlot(FullSample(Path("example.ndax"), cycles, 10, 1), "Sample", 10, 1, None, 2, 0)
        self.assertEqual(list(metric_rows([sample], rate=False)), [("Sample", 1, 100, 4, 80, 80, 3)])
        rows = list(metric_rows([sample], rate=True))
        self.assertEqual([row[-1] for row in rows], [None, None, None, 80])
        self.assertEqual(rows[-1][2:7], (4, 5, .5, 1, 80))
        extended_cycles = cycles + (FullCycle(7, 2, .4, .5, 10),)
        extended = SamplePlot(FullSample(Path("example.ndax"), extended_cycles, 10, 1),
                              "Sample", 10, 1, None, None, 0)
        returned = list(metric_rows([extended], rate=True))[-1]
        self.assertAlmostEqual(returned[6], 60)
        self.assertEqual(returned[7:], (1, 80))

    def test_voltage_profiles_use_first_cycle_in_each_rate_block(self):
        cycles = tuple(FullCycle(i, 1, .9, current, program, i * 2, i * 2 + 1)
                       for i, (program, current) in enumerate(
                           [(3, .15), (3, .15), (8, .15), (8, .15),
                            (13, .75), (13, .75), (18, .15), (18, .15)], 1))
        sample = SamplePlot(FullSample(Path("example.ndax"), cycles, 10, 2), "Sample", 10, 2, None, None, 0)
        self.assertEqual([n for n, _ in choose_profiles(sample, rate=True)], [1, 3, 5])
        self.assertEqual([n for n, _ in choose_profiles(sample, rate=True, manual=(4, 2, 2))], [2, 4])
        self.assertEqual([n for n, _ in choose_profiles(sample, rate=False, manual=(2, 4))], [2, 4])
        curve = VoltageBranch(1, (.001, 1.001), (4.2, 2.8))
        self.assertEqual(specific_capacity(curve, sample.mass_mg).round(10).tolist(), [0, 100])
        self.assertEqual(rate_stage_markers(select_curves([sample], rate=True)),
                         ((1.5, 90., "0.15"), (3.5, 90., "0.75"), (5.5, 90., "0.15")))

    def test_pairing_uses_record_order_when_cycle_id_repeats_at_transition(self):
        branches = [_Branch(False, 3, 3, 1.0, .15), _Branch(True, 3, 5, .9, .15),
                    _Branch(False, 3, 8, 2.0, .75), _Branch(True, 3, 10, 1.6, .75),
                    _Branch(False, 4, 8, 2.0, .75), _Branch(True, 4, 10, 1.5, .75)]
        sample = FullSample(Path("example.ndax"), _pair(branches), 10, 1)
        self.assertEqual(full_points(sample, 1, 10), [(1, 160, 80, .75), (2, 150, 75, .75)])

    def test_best_stops_at_decline_and_earliest_failure_is_in_front(self):
        samples = []
        for name, onset in (("early", 21), ("late", 30), ("middle", 25)):
            cycles = tuple(FullCycle(n, 1, 1.0 if n < onset else .4, .75, 3)
                           for n in range(1, 40))
            sample = FullSample(Path(name + ".cex"), cycles, 10, 0)
            samples.append(SamplePlot(sample, name, 10, 0, None, None, len(samples)))
        complete = select_curves(samples, rate=False)
        self.assertEqual([points[-1][0] for _, points in complete], [39, 39, 39])
        curves = select_curves(samples, rate=False, selection="auto")
        self.assertEqual([sample.name for sample, _ in curves], ["late", "middle", "early"])
        self.assertEqual([points[-1][0] for _, points in curves], [30, 25, 21])
        manual = select_curves([replace(samples[0], first_cycle=8, cutoff=12)], rate=False, selection="manual")
        self.assertEqual([p[0] for p in manual[0][1]], list(range(8, 13)))
        rate = select_curves(samples, rate=True)
        self.assertEqual([points[-1][0] for _, points in rate], [39,39,39])
