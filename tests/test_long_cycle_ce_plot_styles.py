import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib.colors import to_hex
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from long_cycle_ce import CESample, Cycle
from long_cycle_ce_gui import LongCycleCEWorkspace, SampleView
from long_cycle_ce_origin import ce_plot_color


def sample(name, stable_cycles, *, decline=True, suffix=".csv"):
    efficiencies = [99] * stable_cycles + ([93, 86, 72, 64, 55, 48, 40, 35] if decline else [])
    cycles = tuple(Cycle(i, None, None, None, None, ce, "") for i, ce in enumerate(efficiencies, 1))
    source = Path(name + suffix)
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

    def test_cycle_profile_options_are_editable_and_sample_specific(self):
        with TemporaryDirectory() as td:
            settings_file = str(Path(td) / "ce.ini")
            with patch("long_cycle_ce_gui.QSettings", return_value=QSettings(settings_file, QSettings.Format.IniFormat)):
                workspace = LongCycleCEWorkspace()
            try:
                workspace.samples = [sample(name, 20, suffix=".ndax") for name in ("First", "Second")]
                workspace._refresh_records()
                page = workspace.profile_page
                self.assertFalse(page.cycles.isEnabled())
                self.assertIsNone(page.request()[1]["cycles"])
                self.assertEqual(page.request()[1]["diameter_mm"], 12)

                page.cycle_mode.setCurrentIndex(page.cycle_mode.findData("manual"))
                self.assertTrue(page.cycles.isEnabled())
                self.assertIsNone(page.request()[1]["cycles"])
                page.cycles.setText("8，16")
                page.diameter.setValue(16)
                self.assertEqual(page.request()[1]["cycles"], (8, 16))
                self.assertEqual(page.request()[1]["diameter_mm"], 16)
                self.assertIn("2.0106 cm²", page.area.text())
                self.assertEqual(workspace.diameter.text(), "16")

                page.sample.setCurrentIndex(1)
                self.assertIsNone(page.request()[1]["cycles"])
                self.assertEqual(page.request()[1]["diameter_mm"], 12)
                page.sample.setCurrentIndex(0)
                self.assertEqual(page.request()[1]["cycles"], (8, 16))
                self.assertEqual(page.request()[1]["diameter_mm"], 16)
                workspace.diameter.setText("14")
                workspace._edit_diameter()
                self.assertEqual(page.diameter.value(), 14)
                page.cycle_mode.setCurrentIndex(page.cycle_mode.findData("auto"))
                self.assertIsNone(page.request()[1]["cycles"])
            finally:
                workspace.close()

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

    def test_preview_and_export_use_the_same_cycle_range(self):
        workspace = LongCycleCEWorkspace()
        self.addCleanup(workspace.close)
        workspace.samples = [sample("Range", 15)]
        workspace._refresh_records()
        last = workspace.samples[0].cycles()[-1][0]
        self.assertEqual(workspace.export_series()[0].cutoff, last)
        self.assertEqual(workspace.axes.collections[0].get_offsets()[-1, 0], last)
        workspace.view_mode.setCurrentIndex(workspace.view_mode.findData("manual"))
        workspace.first_cycle.setValue(4)
        workspace.cutoff.setValue(9)
        series = workspace.export_series()[0]
        self.assertEqual((series.first_cycle, series.cutoff), (4, 9))
        self.assertEqual(workspace.axes.collections[0].get_offsets()[:, 0].tolist(), list(range(4, 10)))
        workspace.view_mode.setCurrentIndex(workspace.view_mode.findData("auto"))
        self.assertLess(workspace.export_series()[0].cutoff, last)

    def test_sample_selection_and_inspectors_follow_across_views(self):
        with TemporaryDirectory() as td:
            settings_file = str(Path(td) / "ce.ini")
            with patch("long_cycle_ce_gui.QSettings", return_value=QSettings(settings_file, QSettings.Format.IniFormat)):
                workspace = LongCycleCEWorkspace()
            try:
                self.assertIs(workspace.get_primary_action(), workspace.add_button)
                workspace.samples = [sample("First", 20, suffix=".ndax"),
                                     sample("Second", 20, suffix=".ndax"),
                                     sample("Summary", 20, suffix=".csv")]
                workspace._refresh_best()
                workspace._refresh_records()
                self.assertTrue(workspace.table.isHidden())
                self.assertIs(workspace.get_primary_action(), workspace.export_button)
                workspace.sample_selector.setCurrentIndex(1)
                page = workspace.profile_page
                self.assertEqual(workspace._row().name, "Second")
                self.assertEqual(page._sample().name, "Second")
                page.cycle_mode.setCurrentIndex(page.cycle_mode.findData("manual"))
                page.cycles.setText("8, 16")
                page.diameter.setValue(16)
                workspace.show_cycle_profiles()
                self.assertIs(workspace.get_primary_action(), page.generate)
                page.sample.setCurrentIndex(0)
                self.assertEqual(workspace._row().name, "First")
                workspace.tabs.setCurrentIndex(0)
                workspace.sample_selector.setCurrentIndex(1)
                workspace.show_cycle_profiles()
                self.assertEqual(page._sample().name, "Second")
                self.assertEqual(page.cycles.text(), "8, 16")
                self.assertEqual(page.diameter.value(), 16)
                workspace.sample_selector.setCurrentIndex(2)
                self.assertEqual(page._sample().name, "Summary")
                self.assertFalse(page.generate.isEnabled())
                self.assertIn("NDAX", page.cycle_hint.text())
                self.assertIs(workspace.get_primary_action(), workspace.add_button)
                page.inspector_toggle.setChecked(False)
                self.assertTrue(page.inspector_scroll.isHidden())
                page.inspector_toggle.setChecked(True)
                self.assertFalse(page.inspector_scroll.isHidden())
                workspace.inspector_toggle.setChecked(False)
                self.assertTrue(workspace.inspector_scroll.isHidden())
                workspace.inspector_toggle.setChecked(True)
                self.assertFalse(workspace.inspector_scroll.isHidden())
                workspace.table_toggle.setChecked(True)
                self.assertFalse(workspace.table.isHidden())
            finally:
                workspace.close()

    def test_retranslation_preserves_edits_and_plot_limits(self):
        with TemporaryDirectory() as td:
            settings_file = str(Path(td) / "ce.ini")
            with patch("long_cycle_ce_gui.QSettings", return_value=QSettings(settings_file, QSettings.Format.IniFormat)):
                workspace = LongCycleCEWorkspace()
            try:
                workspace.samples = [sample("First", 20, suffix=".ndax")]
                workspace._refresh_best()
                workspace._refresh_records()
                workspace.name.setText("uncommitted name")
                workspace.diameter.setText("14.5")
                workspace.axes.set_xlim(3, 17)
                workspace.axes.set_ylim(40, 105)
                with patch("i18n._language", "en"):
                    workspace.retranslate_language()
                    self.assertEqual(workspace.best.itemText(0), "Not selected")
                    self.assertEqual(workspace.name.text(), "uncommitted name")
                    self.assertEqual(workspace.diameter.text(), "14.5")
                    self.assertEqual(workspace.axes.get_xlim(), (3, 17))
                    self.assertEqual(workspace.axes.get_ylim(), (40, 105))
            finally:
                workspace.close()

    def test_primary_action_tracks_profile_result_and_invalidated_inputs(self):
        with TemporaryDirectory() as td:
            settings_file = str(Path(td) / "ce.ini")
            with patch("long_cycle_ce_gui.QSettings", return_value=QSettings(settings_file, QSettings.Format.IniFormat)):
                workspace = LongCycleCEWorkspace()
            try:
                workspace.samples = [sample("First", 20, suffix=".ndax")]
                workspace._refresh_best()
                workspace._refresh_records()
                workspace.show_cycle_profiles()
                page = workspace.profile_page
                notifications = []
                workspace.primary_action_changed.connect(lambda: notifications.append(True))
                self.assertIs(workspace.get_primary_action(), page.generate)
                branch = SimpleNamespace(
                    areal_capacity=lambda _area: (0, 1),
                    voltage_v=(0, .5),
                )
                curves = tuple(SimpleNamespace(cycle_number=n, instrument_cycle=n+5, plating=branch, stripping=branch)
                               for n in (1, 2, 3))
                result = SimpleNamespace(curves=curves, onset=None, area_cm2=1.13,
                                         endpoint=3, unavailable_cycles=())
                page.show_browser((*page.browser_key(), 3), result)
                self.assertIs(workspace.get_primary_action(), page.export)
                self.assertTrue(page.export.isEnabled())
                self.assertEqual(len(page.axes.collections[0].get_segments()), 3)
                page.cycle_table.selectRow(1)
                self.assertEqual(len(page.axes.collections[0].get_segments()), 1)
                page.cycle_mode.setCurrentIndex(page.cycle_mode.findData("manual"))
                page.cycles.setText("2")
                self.assertIs(page.browser_result, result)
                page.show_all_button.click()
                self.assertEqual(len(page.axes.collections[0].get_segments()), 3)
                page.diameter.setValue(16)
                self.assertIsNone(page.browser_result)
                self.assertIs(workspace.get_primary_action(), page.generate)
                self.assertGreaterEqual(len(notifications), 2)
            finally:
                workspace.close()
