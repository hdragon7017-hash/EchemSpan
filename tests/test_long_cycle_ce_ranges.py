import unittest

from long_cycle_ce import Cycle
from long_cycle_ce_ranges import ce_drawing_order, suggest_range


def series(values, start=1):
    return tuple((number, Cycle(number, None, None, None, None, ce, ""))
                 for number, ce in enumerate(values, start))


class RangeSuggestionTests(unittest.TestCase):
    def test_abrupt_to_zero_from_stable(self):
        cycles = series([97] * 21 + [42, 0, 0])
        self.assertEqual(suggest_range(cycles).cutoff, 23)
        self.assertEqual(suggest_range(cycles, best=True).cutoff, 22)
        self.assertEqual(suggest_range(series([90, 0])).cutoff, 2)

    def test_sustained_slow_decline_and_best(self):
        cycles = series([98] * 40 + list(range(97, 43, -1)))
        normal = suggest_range(cycles)
        best = suggest_range(cycles, best=True)
        self.assertEqual(cycles[normal.cutoff - 1][1].ce_percent, 50)
        self.assertLess(best.cutoff, normal.cutoff)
        self.assertEqual(best.onset, best.cutoff)

    def test_isolated_low_and_missing_do_not_force_crop(self):
        cycles = series([98] * 22 + [42, None] + [98] * 12)
        self.assertEqual(suggest_range(cycles).cutoff, 36)
        self.assertIsNone(suggest_range(cycles).onset)

    def test_large_missing_range_and_no_data(self):
        cycles = series([98] * 22) + series([5, 80], start=100_000_000)
        self.assertEqual(suggest_range(cycles, best=True).cutoff, 100_000_001)
        self.assertEqual(suggest_range(series([None])).cutoff, 0)


class DrawingOrderTests(unittest.TestCase):
    def test_latest_behind_earliest(self):
        self.assertEqual(ce_drawing_order([45, 300, 120]), (1, 2, 0))
        self.assertEqual(ce_drawing_order([300, 120, 45]), (0, 1, 2))

    def test_missing_and_ties_keep_input_order(self):
        self.assertEqual(ce_drawing_order([45, None, 45, None, 300]), (1, 3, 4, 0, 2))
        self.assertEqual(ce_drawing_order([None, None, None]), (0, 1, 2))
        self.assertEqual(ce_drawing_order([10, 10, 10]), (0, 1, 2))
        self.assertEqual(ce_drawing_order([]), ())

    def test_generator_and_cutoff_independent(self):
        # Only onset enters the API: best-sample and manual view cutoffs cannot affect it.
        self.assertEqual(ce_drawing_order(iter([None, 100, 20])), (0, 1, 2))
