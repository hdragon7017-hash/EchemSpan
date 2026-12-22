import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QLabel, QLineEdit, QTextEdit

import i18n
from tafel_analyzer import HelpDialog, TafelMainWindow
from tafel_help import APP_NAME
from tafel_trend import TrendAnalysisDialog, make_trend_records


class LanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_switch_is_immediate_persistent_and_preserves_loaded_data(self):
        with TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "language.ini"), QSettings.Format.IniFormat)
            native_dialogs = self.app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
            with patch.object(i18n, "_settings", return_value=settings), patch.object(i18n, "_language"):
                window = None
                extra = None
                try:
                    i18n.initialize_language(self.app)
                    window = TafelMainWindow()
                    self.assertEqual(window.windowTitle(), APP_NAME)
                    self.assertEqual(window.workbench.top_title.text(), "Workbench")
                    fixture = Path(__file__).resolve().parents[1] / "samples" / "synthetic_chi_case1.txt"
                    window.load_path(fixture)
                    original_data = window.data
                    window.area_input.setValue(1.732)
                    window.workbench.show_page("long_ce")

                    extra = QDialog(window)
                    label = QLabel(i18n.tr("样品 {name} · 第 {number} 圈", "Sample {name} · cycle {number}").format(name="Cu", number=12), extra)
                    edit = QLineEdit(extra)
                    edit.setText("Workbench")
                    edit.setSelection(0, 4)
                    combo = QComboBox(extra)
                    combo.setProperty("userDataCombo", True)
                    combo.addItem("Workbench", r"synthetic/data/sample.ndax")
                    sample_label = QLabel("Workbench", extra)
                    sample_label.setProperty("userDataText", True)
                    logo = QLabel(extra)
                    pixmap = QPixmap(8, 8)
                    pixmap.fill(QColor("red"))
                    logo.setPixmap(pixmap)
                    pixmap_key = logo.pixmap().cacheKey()
                    note = QTextEdit(extra)
                    note.setPlainText("Workbench")
                    note.setPlaceholderText(i18n.tr("备注", "Notes"))
                    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=extra)
                    menu = next(item.menu() for item in window.menuBar().actions() if item.text() == "Language")
                    menu.actions()[1].trigger()
                    self.app.processEvents()

                    self.assertEqual(settings.value("language"), "zh_CN")
                    self.assertIn("跳过行", window.source_label.text())
                    self.assertNotIn("Skipped rows", window.source_label.text())
                    self.assertEqual(i18n.tr("工作台", "Workbench"), "工作台")
                    self.assertEqual(label.text(), "样品 Cu · 第 12 圈")
                    self.assertEqual(edit.text(), "Workbench")
                    self.assertEqual(edit.selectedText(), "Work")
                    self.assertEqual(combo.currentText(), "Workbench")
                    self.assertEqual(sample_label.text(), "Workbench")
                    self.assertFalse(logo.pixmap().isNull())
                    self.assertEqual(logo.pixmap().cacheKey(), pixmap_key)
                    self.assertEqual(note.toPlainText(), "Workbench")
                    self.assertEqual(note.placeholderText(), "备注")
                    self.assertIs(window.data, original_data)
                    self.assertEqual(window.area_input.value(), 1.732)
                    self.assertEqual(window.workbench.current_page, "long_ce")
                    self.assertIn("语言", [item.text() for item in window.menuBar().actions()])
                    self.assertIn("取消", buttons.button(QDialogButtonBox.StandardButton.Cancel).text())

                    menu.actions()[0].trigger()
                    self.app.processEvents()
                    self.assertEqual(label.text(), "Sample Cu · cycle 12")
                    self.assertEqual(window.area_input.value(), 1.732)
                    self.assertIs(window.data, original_data)
                    self.assertEqual(combo.currentText(), "Workbench")
                    self.assertEqual(logo.pixmap().cacheKey(), pixmap_key)
                    self.assertEqual(note.placeholderText(), "Notes")
                    self.assertEqual(settings.value("language"), "en")
                    self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Cancel).text(), "Cancel")
                    english_help = HelpDialog("quick_start")
                    self.assertIn("Single-file Tafel analysis", english_help.browser.toPlainText())
                    english_help.close()
                finally:
                    if extra is not None:
                        extra.close()
                    if window is not None:
                        window.close()
                    settings.clear()
                    i18n.initialize_language(self.app)
                    self.app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, native_dialogs)

    def test_bounded_translation_catalog_and_invalid_language(self):
        with patch.object(i18n, "_CATALOG_LIMIT", 10), patch.object(i18n, "_catalog", i18n.OrderedDict()), patch.object(i18n, "_static_catalog", {}):
            i18n.tr("工作台", "Workbench")
            for number in range(100):
                i18n.tr(f"样品 {number}", f"Sample {number}")
            self.assertEqual(len(i18n._catalog), 10)
            self.assertEqual(i18n._translator("en", "zh_CN")("Workbench"), "工作台")
        with self.assertRaises(ValueError):
            i18n.set_language("fr")

    def test_trend_chart_changes_language_without_losing_analysis_or_zoom(self):
        with TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "language.ini"), QSettings.Format.IniFormat)
            with patch.object(i18n, "_settings", return_value=settings), patch.object(i18n, "_language"):
                i18n.initialize_language(self.app)
                fit = SimpleNamespace(
                    j0_ma_cm2=1, log_j0=0, equilibrium_potential_v=.01,
                    cathodic=SimpleNamespace(slope=-10, r_squared=.99),
                    anodic=SimpleNamespace(slope=20, r_squared=.99),
                )
                row = SimpleNamespace(
                    source_path="sample.txt", sample_name="Workbench", status="成功",
                    result=fit, area_cm2=1, cathodic_range_v=(-.12, -.06), anodic_range_v=(.06, .12),
                )
                dialog = TrendAnalysisDialog(make_trend_records([row]))
                try:
                    dialog.update_analysis()
                    analysis = dialog.analysis
                    dialog.axes.set_xlim(-.3, .4)
                    before_xlim = dialog.axes.get_xlim()
                    self.assertTrue(i18n.set_language("zh_CN", app=self.app, settings=settings))
                    self.assertIs(dialog.analysis, analysis)
                    self.assertEqual(dialog.table.item(0, 1).text(), "Workbench")
                    self.assertEqual(dialog.table.item(0, 4).text(), "成功")
                    self.assertEqual(dialog.axes.get_xlim(), before_xlim)
                    self.assertIn("电流密度", dialog.axes.get_ylabel())
                    self.assertTrue(i18n.set_language("en", app=self.app, settings=settings))
                    self.assertIs(dialog.analysis, analysis)
                    self.assertEqual(dialog.table.item(0, 4).text(), "Success")
                    self.assertEqual(dialog.axes.get_xlim(), before_xlim)
                    self.assertIn("Current density", dialog.axes.get_ylabel())
                finally:
                    dialog.close()
                    settings.clear()
                    i18n.initialize_language(self.app)


if __name__ == "__main__":
    unittest.main()
