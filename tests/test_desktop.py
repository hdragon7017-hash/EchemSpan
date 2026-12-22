"""Use the same public arrays as the on-screen workspaces."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from PyQt6.QtWidgets import QApplication

from desktop_scene import chart_packet, home_packet
from desktop_host import Desktop, dispatch


def unpack(data):
    size = int.from_bytes(data[:8], "little")
    meta = json.loads(data[8:8 + size])
    offset = 8 + (size + 7) // 8 * 8
    for s in meta.get("series", []):
        for key in "xy":
            s[key] = np.frombuffer(data, offset=offset, dtype="<f8", count=s["n"])
            offset += s["n"] * 8
    assert offset == len(data)
    return meta


class DesktopCharts(TestCase):
    def setUp(self):
        self.canvas = FigureCanvasAgg(Figure())
        self.axes = self.canvas.figure.add_subplot()

    def test_dual_axis_exact_values_and_order(self):
        values = np.array([0., .1, np.nextafter(.1, 1.), np.nan, 1.])
        x = [0., .5, .25, .75, 1.]
        self.axes.plot(x, values, label="电压")
        right = self.axes.twinx()
        right.scatter([1, 2], [99.5, 100.1], facecolors="none", edgecolors="blue")
        right.set_ylabel("CE (%)")
        self.axes.axvspan(.1, .4, color="green", alpha=.1)
        self.axes.annotate("2 mA", (.5, .1))
        self.axes.set_xlabel("mAh cm$^{-2}$")
        meta = unpack(chart_packet(self.canvas, "双轴"))
        a, b = meta["series"]
        np.testing.assert_array_equal(a["x"], x)
        np.testing.assert_array_equal(a["y"], values)
        self.assertEqual(b["marker"], "hollow")
        self.assertEqual(b["axis"], 1)
        self.assertEqual(b["width"], 0)
        self.assertEqual(meta["rightLabel"], "CE (%)")
        self.assertEqual(meta["xlabel"], "mAh cm⁻²")
        self.assertEqual(meta["notes"][0]["text"], "2 mA")
        self.assertEqual(meta["bands"][0][:2], [.1, .4])
        self.assertTrue(meta["reference"].startswith("data:image/png;base64,iVBOR"))

    def test_segments_not_joined_or_resampled(self):
        segments = [[[1, 2], [2, 4]], [[3, 5], [5, 8]]]
        self.axes.add_collection(LineCollection(segments))
        data = unpack(chart_packet(self.canvas, "profiles"))
        self.assertEqual(len(data["series"]), 2)
        for original, series in zip(segments, data["series"]):
            np.testing.assert_array_equal(original, np.column_stack([series["x"],series["y"]]))

    def test_empty_or_log_does_not_create_misleading_plot(self):
        with self.assertRaises(ValueError):
            chart_packet(self.canvas, "empty")
        self.axes.semilogy([1., 2.], [1., 3.])
        with self.assertRaises(ValueError):
            chart_packet(self.canvas, "log")


class DesktopActions(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tafel_analyzer import TafelMainWindow
        self.window = TafelMainWindow()
        self.addCleanup(self.window.close)

    def test_home_routes_and_session(self):
        w = self.window
        w.workbench.record_file(Path("sample.txt"), "tafel", "待处理")
        config = unpack(home_packet(w.workbench))
        self.assertEqual(config["count"], 1)
        self.assertEqual(len(config["methods"]), 8)
        for route, *_ in config["methods"]:
            self.assertTrue(dispatch(w, {"action": route}))
            self.assertEqual(w.workbench.route, route)
        self.assertFalse(dispatch(w, {"action": "save_project"}))
        self.assertFalse(dispatch(w, {"action": "drop", "paths": "not a list"}))
        paths = ["synthetic/数据/a.txt", "synthetic/数据/b.txt"]
        with patch.object(w, "import_electrochem_paths") as load:
            self.assertTrue(dispatch(w, {"action": "drop", "paths": paths}))
            load.assert_called_once_with(paths)

    def test_classic_mode_and_missing_component(self):
        w = self.window
        desktop = Desktop(w, classic=True)
        with patch.object(w, "show") as show, patch.object(desktop, "launch") as launch:
            desktop.home()
            desktop.classic = False
            with patch("desktop_host.ENGINE", Mock(is_file=lambda: False)):
                desktop.home()
            self.assertEqual(show.call_count, 2)
            launch.assert_not_called()

    def test_cancel_after_home_close_keeps_session(self):
        from PyQt6.QtWidgets import QMessageBox
        from PyQt6.QtCore import Qt
        w = self.window
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        desktop = Desktop(w)
        w.open_demo()
        original = w.data
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            desktop.resume({})
            prompt.assert_called_once()
        self.assertTrue(w.isVisible())
        self.assertIs(w.data, original)
        w.hide()
        desktop.resume({"action": "full_rate"})
        self.assertEqual(w.workbench.route, "full_rate")
        self.assertIs(w.data, original)
        w.hide()

    def test_unsupported_native_view_falls_back_without_touching_session(self):
        from PyQt6.QtCore import Qt
        w = self.window
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        desktop = Desktop(w)
        desktop.resume({"action": "classic"})
        self.assertTrue(desktop.classic)
        self.assertTrue(w.isVisible())
        self.assertEqual(w.workbench.route, "home")
        w.hide()
