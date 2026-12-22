"""Parity checks for the optional native Aurbach kernels."""
import ctypes
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import aurbach_ce
from aurbach_ce import AurbachError, AurbachResult, _summarize_steps
from compute_native import bind


class AurbachNativeParityTest(unittest.TestCase):
    def setUp(self):
        if bind("es_ace_capacity", ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
                ctypes.c_double, ctypes.POINTER(ctypes.c_double)) is None:
            self.skipTest("native computation DLL is unavailable")

    def test_capacity_and_rejection_match_python(self):
        for capacities, start in [([0., .1, .2], 0.), ([0., .1, .09998, .2], 0.),
                                  ([0., .1, .099999, .2], 0.), ([0., .2], 2.),
                                  ([0.], 0.), ([0., float("nan")], 0.), ([.1, .1], 0.)]:
            frame = pd.DataFrame({"Step": [1] * len(capacities), "Step_Index": [2] * len(capacities),
                                  "Status": ["CC_Chg"] * len(capacities),
                                  "Time": [start] * len(capacities), "Voltage": [.5] * len(capacities),
                                  "Current(mA)": [1.] * len(capacities),
                                  "Charge_Capacity(mAh)": capacities})
            def run():
                try:
                    return _summarize_steps(frame)
                except AurbachError as exc:
                    return str(exc)
            with self.subTest(capacities=capacities, start=start):
                actual = run()
                with patch.object(aurbach_ce, "bind", return_value=None):
                    expected = run()
                self.assertEqual(actual, expected)

    def test_group_boundaries_and_median_match_python(self):
        rng = np.random.default_rng(8321)
        lengths = [1, 2, 3, 4, 8, 9]
        nums = np.repeat(np.arange(1, len(lengths) + 1), lengths)
        frame = pd.DataFrame({"Step": nums, "Step_Index": nums % 3,
                              "Status": ["Rest"] * len(nums), "Time": rng.random(len(nums)),
                              "Voltage": rng.random(len(nums)), "Current(mA)": rng.normal(size=len(nums))})
        actual = _summarize_steps(frame)
        with patch.object(aurbach_ce, "bind", return_value=None):
            expected = _summarize_steps(frame)
        self.assertEqual(actual, expected)

    def test_efficiency_matches_python(self):
        for cycles, qc, qs, qt in [(10, .5, .987, 1.), (0, 0., 1., 2.), (0, 0., 1., 0.)]:
            obj = SimpleNamespace(cycles=cycles, qc_mah=qc, qs_mah=qs, qt_mah=qt)
            def run():
                try:
                    return AurbachResult.ce_percent.fget(obj)
                except ZeroDivisionError:
                    return "zero division"
            actual = run()
            with patch.object(aurbach_ce, "bind", return_value=None):
                expected = run()
            self.assertEqual(actual, expected)
