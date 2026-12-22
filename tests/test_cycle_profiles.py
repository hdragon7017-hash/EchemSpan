import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from dataclasses import replace

from cycle_profiles import (
    CEError, CycleProfile, VoltageBranch, _select_cycles, electrode_area_cm2, read_profiles, select_export_profiles,
)
from half_cell_overpotential import measure_overpotential
from long_cycle_ce import CESample, Cycle
from long_cycle_ce_ranges import RangeSuggestion


class CycleProfilesTests(unittest.TestCase):
    def test_signed_plateaus_and_resolved_nucleation_exclude_terminal_cutoff(self):
        capacity = tuple(i / 20 for i in range(21))
        plated = VoltageBranch(2, capacity, (.15, .02, -.045, -.045, -.021, *([-.02] * 16)))
        stripped = VoltageBranch(3, capacity, (*([.035] * 18), .10, .5, 1.0))
        curve = CycleProfile(1, 6, plated, stripped, 99., "")
        row = measure_overpotential(curve, 2.)
        self.assertEqual((row.plating_mv, row.stripping_mv, row.nucleation_mv), (-20., 35., 25.))
        self.assertEqual((row.dip_mv, row.dip_capacity), (-45., .05))
        no_dip = replace(curve, plating=replace(plated, voltage_v=(-.02,) * 21))
        self.assertIsNone(measure_overpotential(no_dip, 2.).nucleation_mv)
        self.assertIsNone(measure_overpotential(replace(curve, ce_percent=None), 2.).plating_mv)

    def test_overpotential_records_activation_separately_and_retains_browser_scope_on_export(self):
        result = self.read(self.data(range(1, 7), activation=2), browse_end=3)
        rows = [(row.activation, row.formal_cycle, row.instrument_cycle) for row in result.overpotentials]
        self.assertEqual(rows, [(True, 1, 5), (True, 2, 6), (False, 1, 7), (False, 2, 8), (False, 3, 9)])
        self.assertEqual(len(result.activation_curves), 2)
        self.assertEqual(select_export_profiles(result, cycles=(1,)).overpotentials, result.overpotentials)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "sample.ndax"
        self.source.touch()

    def data(self, numbers, *, single_strip=None, invalid=(), activation=0):
        rows = []
        cycles = []
        for number in numbers:
            deposition_step, stripping_step = number * 2, number * 2 + 1
            cycles.append(Cycle(
                number + 4, deposition_step, stripping_step, .55, .50,
                None if number in invalid else 100 * .5 / .55,
                "incomplete" if number in invalid else "",
            ))
            for status, step, column in (
                ("CC_DChg", deposition_step, "Discharge_Capacity(mAh)"),
                ("CC_Chg", stripping_step, "Charge_Capacity(mAh)"),
            ):
                count = 1 if status == "CC_Chg" and number == single_strip else 2
                for index in range(count):
                    row = {"Step": step, "Status": status, "Voltage": .05 + index * .8,
                           "Charge_Capacity(mAh)": 0.0, "Discharge_Capacity(mAh)": 0.0}
                    row[column] = .2 + index * .5
                    rows.append(row)
        sample = CESample(self.source, tuple(cycles), activation, "test", .565, .565, 1000, "test")
        return sample, pd.DataFrame(rows)

    def read(self, data, **kwargs):
        with patch("cycle_profiles.read_cycling_records", return_value=data) as read, patch(
            "cycle_profiles.suggest_range", return_value=RangeSuggestion(50, 36, "test")
        ):
            result = read_profiles(self.source, **kwargs)
        read.assert_called_once()
        return result

    def test_auto_selects_round_cycles_and_preserves_real_branches(self):
        analysis = self.read(self.data(range(1, 57)))
        self.assertEqual(tuple(c.cycle_number for c in analysis.curves), (1, 10, 20, 30, 36))
        self.assertEqual(analysis.onset, 36)
        self.assertEqual(analysis.endpoint, 36)
        self.assertEqual(analysis.curves[0].instrument_cycle, 5)
        self.assertEqual(analysis.curves[0].plating.capacity_mah, (.2, .7))
        self.assertAlmostEqual(analysis.curves[0].stripping.voltage_v[-1], .85)
        self.assertAlmostEqual(analysis.area_cm2, math.pi * .6**2)
        for branch in (analysis.curves[0].plating, analysis.curves[0].stripping):
            self.assertEqual(branch.areal_capacity(analysis.area_cm2)[0], 0)
            self.assertAlmostEqual(branch.areal_capacity(analysis.area_cm2)[-1], .5 / analysis.area_cm2)
        self.assertAlmostEqual(analysis.current_density, .565 / analysis.area_cm2)

    def test_nearest_eligible_to_onset_and_sparse_selection(self):
        analysis = self.read(self.data((1, 2, 15, 34, 39, 50), invalid=(34,)))
        self.assertEqual(analysis.endpoint, 39)
        self.assertEqual(tuple(c.cycle_number for c in analysis.curves), (1, 2, 15, 39))
        self.assertEqual(_select_cycles((1, 2, 3), 3), (1, 2, 3))

    def test_single_point_branch_excluded_automatically(self):
        analysis = self.read(self.data((1, 10, 20, 30, 36, 37), single_strip=36))
        self.assertEqual(analysis.endpoint, 37)
        self.assertNotIn(36, [c.cycle_number for c in analysis.curves])
        with self.assertRaisesRegex(CEError, "完整"):
            self.read(self.data((1, 10, 20, 36), single_strip=36), cycles=(1, 36))

    def test_unconfirmed_onset_uses_last_eligible(self):
        data = self.data((1, 4, 7, 9), invalid=(9,))
        with patch("cycle_profiles.read_cycling_records", return_value=data), patch(
            "cycle_profiles.suggest_range", return_value=RangeSuggestion(9, None, "test")
        ):
            analysis = read_profiles(self.source)
        self.assertIsNone(analysis.onset)
        self.assertEqual(analysis.endpoint, 7)
        self.assertEqual([c.cycle_number for c in analysis.curves], [1, 4, 7])

    def test_manual_selection_rejects_missing_and_invalid_numbers(self):
        data = self.data(range(1, 11))
        analysis = self.read(data, cycles=(10, 1, 5))
        self.assertEqual([c.cycle_number for c in analysis.curves], [1, 5, 10])
        without_first = self.read(data, cycles=(8, 3))
        self.assertEqual([c.cycle_number for c in without_first.curves], [3, 8])
        self.assertEqual(without_first.endpoint, 8)
        self.assertEqual([c.cycle_number for c in self.read(data, cycles=(2,)).curves], [2])
        self.assertEqual(len(self.read(data, cycles=(1, 2, 3, 4, 5, 6)).curves), 6)
        for selection in ((1, 1), (1, 999), (1, True), (), (0,), (-1,)):
            with self.subTest(selection=selection), self.assertRaises(CEError):
                self.read(data, cycles=selection)

    def test_rounding_keeps_middle_cycles_separated(self):
        self.assertEqual(_select_cycles(tuple(range(1, 31)), 30), (1, 10, 15, 25, 30))

    def test_unresolved_activation_requires_manual_choice(self):
        data = self.data(range(1, 11), activation=None)
        with self.assertRaisesRegex(CEError, "活化"):
            self.read(data)
        result = self.read(data, activation_count=0)
        self.assertEqual(result.activation_count, 0)

    def test_incomplete_first_and_invalid_diameter_rejected(self):
        with self.assertRaisesRegex(CEError, "首圈"):
            self.read(self.data((1, 2), invalid=(1,)))
        manual = self.read(self.data((1, 2), invalid=(1,)), cycles=(2,))
        self.assertEqual([c.cycle_number for c in manual.curves], [2])
        self.assertAlmostEqual(electrode_area_cm2(12), math.pi * 0.6**2)
        self.assertAlmostEqual(electrode_area_cm2("12"), math.pi * 0.6**2)
        self.assertAlmostEqual(self.read(self.data((1, 2)), diameter_mm="12").area_cm2,
                               electrode_area_cm2(12))
        for value in (0, -1, float("nan"), float("inf"), True, "bad"):
            with self.subTest(value=value):
                with self.assertRaises(CEError):
                    electrode_area_cm2(value)
                with self.assertRaises(CEError):
                    self.read(self.data((1, 2)), diameter_mm=value)

    def test_unsupported_source_does_not_parse_table(self):
        source = self.source.with_suffix(".xlsx")
        source.touch()
        with self.assertRaisesRegex(CEError, "NDAX"), patch("cycle_profiles.read_cycling_records") as read:
            read_profiles(source)
        read.assert_not_called()

    def test_browser_includes_all_drawable_cycles_and_reports_missing(self):
        sample, frame = self.data(range(1, 11), single_strip=2, invalid=(3,))
        frame.loc[(frame["Step"] == 13) & (frame["Status"] == "CC_Chg"), "Voltage"] = float("nan")
        result = self.read((sample, frame), browse_end=8)
        self.assertEqual(result.endpoint, 8)
        self.assertEqual([curve.cycle_number for curve in result.curves], [1, 3, 4, 5, 7, 8])
        self.assertEqual(result.unavailable_cycles, (2, 6))
        self.assertIsNone(result.curves[1].ce_percent)
        self.assertEqual(result.curves[1].issue, "incomplete")
        self.assertEqual(result.curves[-1].instrument_cycle, 12)
        self.assertEqual(result.curves[-1].stripping.areal_capacity(result.area_cm2)[0], 0)

    def test_browser_can_show_later_cycles_when_first_is_incomplete(self):
        result = self.read(self.data(range(1, 5), single_strip=1), browse_end=99)
        self.assertEqual(result.endpoint, 4)
        self.assertEqual(result.unavailable_cycles, (1,))
        self.assertEqual([curve.cycle_number for curve in result.curves], [2, 3, 4])
        with self.assertRaisesRegex(CEError, "首圈"):
            select_export_profiles(result)
        self.assertEqual([curve.cycle_number for curve in select_export_profiles(result, (3,)).curves], [3])

    def test_export_selection_uses_browser_data_without_rereading(self):
        result = self.read(self.data(range(1, 57)), browse_end=50)
        with patch("cycle_profiles.read_cycling_records", side_effect=AssertionError("unexpected reread")):
            automatic = select_export_profiles(result)
            self.assertEqual([curve.cycle_number for curve in automatic.curves], [1, 10, 20, 30, 36])
            self.assertEqual(automatic.endpoint, 36)
            manual = select_export_profiles(result, (50, 3, 18))
            self.assertEqual([curve.cycle_number for curve in manual.curves], [3, 18, 50])
            self.assertEqual(manual.endpoint, 50)
            self.assertIs(manual.curves[0], result.curves[2])
        self.assertEqual(len(result.curves), 50)
        for cycles in ((1, 1), (51,), (0,), (True,), ()):
            with self.subTest(cycles=cycles), self.assertRaises(CEError):
                select_export_profiles(result, cycles)

    def test_auto_export_excludes_ce_incomplete_even_if_curve_can_be_browsed(self):
        result = self.read(self.data(range(1, 41), invalid=(36,)), browse_end=40)
        self.assertIn(36, [curve.cycle_number for curve in result.curves])
        automatic = select_export_profiles(result)
        self.assertEqual(automatic.endpoint, 35)
        self.assertNotIn(36, [curve.cycle_number for curve in automatic.curves])
        self.assertEqual(select_export_profiles(result, (36,)).curves[0].cycle_number, 36)

    def test_browser_rejects_invalid_bounds_and_conflicting_selections(self):
        data = self.data(range(1, 5))
        for end in (True, 0, -1, 1.5):
            with self.subTest(end=end), self.assertRaises(CEError):
                self.read(data, browse_end=end)
        with self.assertRaises(CEError):
            self.read(data, browse_end=4, cycles=(1,))


if __name__ == "__main__":
    unittest.main()
