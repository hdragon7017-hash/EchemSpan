import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib.colors import to_hex
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from long_cycle_ce import CESample, Cycle
from long_cycle_ce_gui import LongCycleCEWorkspace, SampleView
from long_cycle_ce_origin import ce_plot_color


def sample(name, stable_cycles, *, decline=True):
    efficiencies = [99] * stable_cycles + ([93, 86, 72, 64, 55, 48, 40, 35] if decline else [])
    cycles = tuple(Cycle(i, None, None, None, None, ce, "") for i, ce in enumerate(efficiencies, 1))
    source = Path(f"{name}.csv")
    return SampleView(CESample(source, cycles, 0, "", None, None, None, ""), name)


def plot_styles(workspace):
    return {
        points.get_label(): (points.get_zorder(), to_hex(points.get_facecolors()[0]))
        for points in workspace.axes.collections
    }


class CEPlotStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_decline_order_and_colors_survive_reimport_and_best_selection(self):
        with TemporaryDirectory() as td:
            settings_file = str(Path(td) / "ce.ini")
            settings_factory = lambda *_: QSettings(settings_file, QSettings.Format.IniFormat)
            with patch("long_cycle_ce_gui.QSettings", side_effect=settings_factory):
                first = LongCycleCEWorkspace()
                second = LongCycleCEWorkspace()
            try:
                early, middle, late = (sample("Z", 15), sample("B", 20), sample("A", 25))
                undetermined = sample("Missing", 14, decline=False)
                first.samples = [middle, undetermined, early, late]
                first._refresh_best()
                first._refresh_records()
                original = plot_styles(first)
                expected = ["Z", "B", "A", "Missing"]
                self.assertEqual(sorted(original, key=lambda name: -original[name][0]), expected)
                first.best.setCurrentIndex(first.best.findData(str(early.data.source)))
                first.view_mode.setCurrentIndex(1)
                self.assertEqual(plot_styles(first), original)

                second.samples = [late, early, undetermined, middle]
                second._refresh_best()
                second._refresh_records()
                self.assertEqual(plot_styles(second), original)
                exported = {series.name: ce_plot_color(series.style_index) for series in second.export_series()}
                self.assertEqual(exported, {name: style[1] for name, style in original.items()})
            finally:
                first.close()
                second.close()
