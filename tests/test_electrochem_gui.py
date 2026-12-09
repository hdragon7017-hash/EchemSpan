import os
from pathlib import Path
from shutil import copyfile
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl
from PyQt6.QtGui import QDropEvent
from PyQt6.QtWidgets import QApplication

from tafel_analyzer import TafelMainWindow


class ElectrochemImportGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.window = TafelMainWindow()
        self.addCleanup(self.window.close)
        # Routing fixtures contain empty files. The workspace tests exercise parsing and drawing.
        self.start_analysis = self.enterContext(patch.object(self.window.aurbach_workspace, "start_analysis"))
        self.assertEqual(self.window.windowTitle(), "EchemSpan")
        self.assertEqual(self.window.workbench.current_page, "home")

    def _text_file(self, filename):
        source = self.root / filename
        fixture = Path(__file__).resolve().parents[1] / "samples" / "synthetic_chi_case1.txt"
        copyfile(fixture, source)
        return source

    def test_automatic_multi_select_routes_each_format_once(self):
        tafel = self._text_file("铜箔-塔菲尔.txt")
        ndax = self.root / "铜箔-ACE-1.NDAX"
        ndax.touch()
        selection = ([str(tafel), str(ndax), str(ndax)], "")
        with patch("tafel_analyzer.QFileDialog.getOpenFileNames", return_value=selection):
            self.window.import_menu.actions()[0].trigger()
        self.assertEqual(Path(self.window.current_source_path), tafel)
        self.start_analysis.assert_called_once_with()
        self.assertIsNone(self.window.batch_dialog)
        self.assertEqual(self.window.workbench.current_page, "aurbach")
        self.assertEqual(Path(self.window.aurbach_workspace.source_input.text()), ndax.resolve())
        self.window.reopen_workbench_file(tafel, "tafel")
        self.assertEqual(self.window.workbench.current_page, "tafel")
        self.assertEqual(Path(self.window.current_source_path), tafel)

    def test_multiple_ndax_can_be_opened_individually(self):
        files = [self.root / name for name in ("Cu-ACE-1.ndax", "Cu-ACE-2.ndax")]
        for path in files:
            path.touch()
        self.window.import_electrochem_paths(files)
        self.assertEqual(self.window.workbench.current_page, "files")
        self.assertFalse(self.window.aurbach_workspace.source_input.text())
        self.window.reopen_workbench_file(files[1], "aurbach")
        self.assertEqual(Path(self.window.aurbach_workspace.source_input.text()), files[1].resolve())

    def test_ambiguous_ndax_requires_confirmation_on_drop(self):
        path = self.root / "unnamed.ndax"
        path.touch()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        drop = QDropEvent(QPointF(1, 1), Qt.DropAction.CopyAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        with patch.object(self.window, "_confirm_ndax_method", return_value=None) as confirm, patch.object(
            self.window, "open_aurbach_ce"
        ) as launch:
            self.window.dropEvent(drop)
        confirm.assert_called_once_with(path)
        launch.assert_not_called()
        self.assertTrue(drop.isAccepted())

    def test_manual_choices_bypass_filename_classification(self):
        source = self._text_file("other_CV.csv")
        with patch("tafel_analyzer.QFileDialog.getOpenFileNames", return_value=([str(source)], "")), patch(
            "tafel_analyzer.classify_import", side_effect=AssertionError("unexpected classification")
        ):
            actions = {action.text(): action for action in self.window.import_menu.actions()}
            actions["按 Tafel 导入文件…"].trigger()
            self.assertEqual(self.window.workbench.current_page, "tafel")
            actions["按 Aurbach CE 导入…"].trigger()
        self.assertEqual(Path(self.window.current_source_path), source)
        self.assertEqual(self.window.workbench.current_page, "aurbach")
