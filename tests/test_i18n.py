import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtWidgets import QApplication, QDialogButtonBox

import i18n
from tafel_analyzer import HelpDialog, TafelMainWindow
from tafel_help import APP_NAME


class LanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_first_launch_is_english_and_saved_language_applies_next_launch(self):
        with TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "language.ini"), QSettings.Format.IniFormat)
            native_dialogs = self.app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
            with patch.object(i18n, "_settings", return_value=settings), patch.object(i18n, "_language"):
                try:
                    i18n.initialize_language(self.app)
                    english = TafelMainWindow()
                    self.assertEqual(english.windowTitle(), APP_NAME)
                    self.assertEqual(english.workbench.top_title.text(), "Workbench")
                    english.workbench.show_page("long_ce")
                    self.assertIn("long-cycle", english.workbench.top_title.text().lower())
                    english_help = HelpDialog("quick_start")
                    self.assertIn("Single-file Tafel analysis", english_help.browser.toPlainText())
                    english_help.close()

                    menu = next(item.menu() for item in english.menuBar().actions() if item.text() == "Language")
                    self.assertTrue(menu.actions()[0].isChecked())
                    with patch("i18n.QMessageBox.information") as dialog:
                        menu.actions()[1].trigger()
                        dialog.assert_called_once()
                    self.assertEqual(settings.value("language"), "zh_CN")
                    self.assertEqual(i18n.tr("工作台", "Workbench"), "Workbench")
                    self.app.processEvents()
                    english.close()

                    i18n.initialize_language(self.app)
                    chinese = TafelMainWindow()
                    self.assertEqual(chinese.windowTitle(), APP_NAME)
                    self.assertEqual(chinese.workbench.top_title.text(), "工作台")
                    self.assertIn("语言", [item.text() for item in chinese.menuBar().actions()])
                    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
                    self.assertIn("取消", buttons.button(QDialogButtonBox.StandardButton.Cancel).text())
                    self.app.processEvents()
                    chinese.close()
                    self.app.processEvents()
                finally:
                    settings.clear()
                    i18n.initialize_language(self.app)
                    self.app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, native_dialogs)
