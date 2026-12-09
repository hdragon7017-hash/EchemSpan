import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from aurbach_gui import AurbachWorkspace


class AurbachWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = self.root / "sample.ndax"
        self.source.write_bytes(b"source")
        self.workspace = AurbachWorkspace()
        self.addCleanup(self.workspace.close)
        self.errors = []
        self.workspace._error = self.errors.append
        self.events = []
        self.workspace.file_state_changed.connect(
            lambda path, status, outputs: self.events.append((path, status, tuple(outputs)))
        )
        self.result = types.SimpleNamespace(
            time_s=np.array([0.0, 30.0, 60.0]),
            voltage_v=np.array([-0.01, 0.02, 1.0]),
            ce_percent=99.38, cycles=10, removed_rest_s=120.0, duration_h=60 / 3600,
            qt_mah=3.390609, qt_program_step=6, qc_mah=1.13, qc_program_step=10,
            qs_mah=3.300030, qs_program_step=12, qs_cutoff_v=1.0,
        )

    def wait_worker(self):
        worker = self.workspace.worker
        self.assertIsNotNone(worker)
        loop = QEventLoop()
        worker.finished.connect(loop.quit)
        QTimer.singleShot(10000, loop.quit)
        loop.exec()
        self.app.processEvents()
        self.assertIsNone(self.workspace.worker)

    def test_analysis_populates_plot_result_and_catalog(self):
        with patch("aurbach_ce.process_ndax", return_value=self.result) as process, patch(
            "aurbach_gui.QFileDialog.getOpenFileName", return_value=(str(self.source), "")
        ):
            self.workspace.source_button.click()
            self.wait_worker()
        process.assert_called_once_with(self.source.resolve())
        self.assertIs(self.workspace.result, self.result)
        self.assertEqual(len(self.workspace.axes.lines), 1)
        np.testing.assert_allclose(self.workspace.axes.lines[0].get_xdata(), [0, 30 / 3600, 60 / 3600])
        self.assertIn("99.3800%", self.workspace.result_label.text())
        self.assertIn("工步 6", self.workspace.result_label.text())
        self.assertIn("工步 10", self.workspace.result_label.text())
        self.assertIn("工步 12", self.workspace.result_label.text())
        self.assertEqual(self.events[-1], (str(self.source.resolve()), "已分析", ()))
        self.assertEqual(self.source.read_bytes(), b"source")

    def test_export_from_fresh_source_and_reselection_clear_stale_data(self):
        self.workspace._select_source(self.source)
        project = self.root / "result.opju"
        preview = project.with_suffix(".png")
        self.workspace.destination_input.setText(str(project))
        self.workspace.area_input.setText("1.13")
        def export(path, result, **options):
            project.write_bytes(b"project")
            preview.write_bytes(b"preview")
            self.assertEqual(path, project)
            self.assertIs(result, self.result)
            self.assertEqual(options["area_cm2"], 1.13)
            return project, preview

        with patch("aurbach_ce.process_ndax", return_value=self.result), patch(
            "aurbach_ce.export_origin_project", side_effect=export
        ):
            self.workspace.start_export()
            self.wait_worker()
        self.assertEqual(self.events[-1], (str(self.source.resolve()), "已导出", (str(project), str(preview))))
        self.assertTrue(self.workspace.preview_button.isEnabled())
        other = self.root / "other.ndax"
        other.touch()
        self.workspace._select_source(other)
        self.assertIsNone(self.workspace.result)
        self.assertFalse(self.workspace.preview_button.isEnabled())
        self.assertEqual(len(self.workspace.axes.lines), 0)
        self.assertEqual(self.workspace.destination_input.text(), "")
        self.assertEqual(self.workspace.sample_input.text(), "other")
        self.assertEqual(self.events[-1], (str(other.resolve()), "待分析", ()))

    def test_declined_overwrite_and_source_change_during_worker_are_blocked(self):
        self.workspace._select_source(self.source)
        project = self.root / "result.opju"
        project.with_suffix(".png").write_bytes(b"existing")
        self.workspace.destination_input.setText(str(project))
        with patch("aurbach_gui.confirm_origin_output", return_value=None) as confirm:
            self.workspace.start_export()
        self.assertIsNone(self.workspace.worker)
        confirm.assert_called_once_with(self.workspace, project)
        self.workspace.worker = object()
        self.assertFalse(self.workspace._select_source(self.root / "another.ndax"))
        self.assertEqual(self.workspace._source_path, self.source.resolve())
        self.workspace.worker = None
        self.assertEqual(project.with_suffix(".png").read_bytes(), b"existing")

    def test_analysis_failure_clears_result_and_reports_file_status(self):
        self.workspace._select_source(self.source)
        with patch("aurbach_ce.process_ndax", side_effect=ValueError("工步异常")):
            self.workspace.start_analysis()
            self.wait_worker()
        self.assertIsNone(self.workspace.result)
        self.assertEqual(len(self.workspace.axes.lines), 0)
        self.assertIn("工步异常", self.events[-1][1])
        self.assertIn("工步异常", self.errors)

    def test_export_failure_keeps_new_analysis_without_claiming_output(self):
        self.workspace._select_source(self.source)
        project = self.root / "failure.opju"
        self.workspace.destination_input.setText(str(project))
        with patch("aurbach_ce.process_ndax", return_value=self.result), patch(
            "aurbach_ce.export_origin_project", side_effect=ValueError("Origin 不可用")
        ):
            self.workspace.start_export()
            self.wait_worker()
        self.assertIs(self.workspace.result, self.result)
        self.assertIn("99.3800%", self.workspace.result_label.text())
        self.assertIn("导出失败", self.events[-1][1])
        self.assertEqual(self.events[-1][2], ())
        self.assertFalse(self.workspace.preview_button.isEnabled())
        self.assertFalse(project.exists())


if __name__ == "__main__":
    unittest.main()
