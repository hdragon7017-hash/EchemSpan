"""Regression checks for first use, direct imports and shutdown."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from tafel_analyzer import TafelMainWindow


class StartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = TafelMainWindow()
        self.addCleanup(self.window.close)
        self.shell = self.window.workbench

    def test_home_navigation_and_close_do_not_build_analysis_pages(self):
        for route in ("files", "templates", "tafel", "home"):
            self.shell.show_page(route)
        self.assertIn("full_rate", self.window.full_workspaces)
        self.assertTrue(self.window.close())
        self.assertFalse(self.window._workspaces)

    def test_profiles_share_one_page_and_keep_tab_routing(self):
        self.shell.show_page("cycle_profiles")
        page = self.window.long_cycle_workspace
        self.assertIs(page.tabs.currentWidget(), page.profile_page)
        self.shell.show_page("home")
        self.shell.show_page("long_ce")
        self.assertEqual(page.tabs.currentIndex(), 0)
        self.assertEqual(self.window._workspaces, {"long_ce": page})

    def test_direct_access_and_navigation_reuse_widgets(self):
        page = self.window.full_workspaces["full_rate"]
        self.assertEqual(self.window._workspaces, {"full_rate": page})
        self.shell.show_page("full_rate")
        self.assertIs(self.shell.stack.currentWidget(), page)
        self.shell.show_page("symmetric_cycle")
        self.assertIs(self.shell.stack.currentWidget(), self.window.symmetric_workspace)
        self.assertEqual(set(self.window._workspaces), {"full_rate", "symmetric_cycle"})
        with patch.object(page, "worker", object()), patch.object(self.window, "show_error") as error:
            self.assertFalse(self.window.close())
            error.assert_called_once()
        self.assertEqual(len(self.window._workspaces), 2)
