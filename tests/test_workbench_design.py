"""Workflows shared by the visual shell and the real analysis pages."""
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

from tafel_analyzer import TafelMainWindow


class WorkbenchDesignTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = TafelMainWindow()
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.hide)
        self.shell = self.window.workbench
        self.window.show()
        self.app.processEvents()

    def test_responsive_tiles_keep_routes_and_keyboard_access(self):
        self.assertEqual(len(self.shell.tiles), 8)
        for width, columns in ((960, 4), (800, 2), (1366, 4)):
            self.window.resize(width, 750)
            # The scroll area's viewport settles after the grid's LayoutRequest.
            for _ in range(4):
                self.app.processEvents()
            self.assertEqual(self.shell._tile_columns, columns)
            self.assertEqual(self.shell._pages["home"].horizontalScrollBar().maximum(), 0)
            for index, tile in enumerate(self.shell.tiles):
                self.assertIs(self.shell.tile_grid.itemAtPosition(*divmod(index, columns)).widget(), tile)
                self.assertNotEqual(tile.focusPolicy(), Qt.FocusPolicy.NoFocus)
        self.assertFalse(self.window._workspaces)
        for tile in self.shell.tiles:
            QTest.keyClick(tile, Qt.Key.Key_Space)
            self.assertEqual(self.shell.route, tile.route)
            self.shell.go_back()
            self.assertEqual(self.shell.current_page, "home")

    def test_import_prompt_uses_real_tafel_route_and_releases_plot(self):
        self.shell.show_page("tafel")
        self.app.processEvents()
        prompt = self.window.canvas.empty_prompt
        self.assertTrue(prompt.isVisible())
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")):
            prompt.pick.click()
        self.assertTrue(prompt.isVisible())
        source = Path(__file__).resolve().parents[1] / "samples" / "synthetic_chi_case1.txt"
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(source)], "")):
            prompt.pick.click()
        self.app.processEvents()
        self.assertIsNotNone(self.window.data)
        self.assertTrue(prompt.isHidden())
        self.assertTrue(self.window.canvas.isVisible())

    def test_empty_battery_pages_keep_import_available(self):
        for route in ("full_cycling", "full_rate", "symmetric_cycle", "symmetric_rate"):
            self.shell.show_page(route)
            self.app.processEvents()
            page = self.window.workspace_for(route)
            self.assertTrue(page.remove_button.isHidden())
            self.assertTrue(page.canvas.empty_prompt.isVisible())
            with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")) as dialog:
                page.canvas.empty_prompt.pick.click()
                dialog.assert_called_once()
            self.assertTrue(page.canvas.empty_prompt.isVisible())

    def test_filter_keeps_source_and_output_identity_on_status_change(self):
        b = self.shell
        b.record_file("One.ndax", "full_cycling", "Pending")
        b.record_file("Two.txt", "tafel", "Ready", ("result.png",))
        b.show_page("files")
        b.file_table.selectRow(1)
        b.file_filter.setText("TAFEL")
        self.assertTrue(b.file_table.isRowHidden(0))
        self.assertIn("result.png", b.file_details.toPlainText())
        b.file_filter.setText("pending")
        self.assertFalse(b.file_table.isRowHidden(0))
        self.assertTrue(b.file_details.isHidden())
        b.record_file("One.ndax", "full_cycling", "Ready")
        self.assertTrue(b.empty_label.isVisible())
        b.file_filter.clear()
        self.assertEqual(b.file_table.rowCount(), 2)
        self.assertFalse(b.file_table.isRowHidden(1))
        with patch.object(self.window, "reopen_workbench_file") as reopen:
            b.file_table.cellWidget(1, 6).click()
            reopen.assert_called_once_with(str(Path("Two.txt").absolute()), "tafel")

