import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtWidgets import QApplication, QWidget
from electrochem_workbench import WorkbenchShell


class Host(QWidget):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.aurbach_workspace = self
        self.long_cycle_workspace = self
    def open_file_dialog(self): self.calls.append('import')
    def open_tafel_files(self): self.calls.append('tafel import')
    def choose_folder(self): self.calls.append('folder')
    def open_batch_analysis(self): self.calls.append('batch')
    def open_aurbach_ce(self, source=None): self.calls.append(('aurbach import', source))
    def open_long_cycle_ce(self, pick=False): self.calls.append(('long CE', pick))
    def open_project(self): self.calls.append('open project')
    def save_project(self): self.calls.append('save project')
    def open_demo(self): self.calls.append('demo')
    def load_path(self, path): self.calls.append(('load', path))
    def reopen_workbench_file(self, path, method): self.calls.append(('open', path, method))
    def show_export_settings(self): self.calls.append('aurbach settings')
    def show_tafel_export_settings(self): self.calls.append('tafel settings')
    def sync_workbench_files(self): self.calls.append('sync')


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = Host()
        self.shell = WorkbenchShell(self.host, QWidget(), QWidget(), QWidget())

    def tearDown(self):
        self.shell.close()
        self.host.close()

    def test_navigation_all_pages_and_planned_details(self):
        self.assertEqual(self.shell.current_page, 'home')
        for name in ('home', 'files', 'templates', 'half', 'symmetric', 'full', 'common', 'tafel', 'aurbach', 'long_ce'):
            self.shell.show_page(name)
            self.assertEqual(self.shell.current_page, name)
        self.assertIn('sync', self.host.calls)
        self.shell._show_planned('倍率性能', '倍率曲线', 'full')
        self.assertEqual(self.shell.current_page, 'full')
        self.assertEqual(self.shell.detail_title.text(), '倍率性能')
        with self.assertRaises(ValueError):
            self.shell.show_page('not-a-page')

    def test_file_identity_outputs_and_reopen(self):
        with tempfile.TemporaryDirectory() as temp:
            a, b = Path(temp) / 'a' / 'sample.txt', Path(temp) / 'b' / 'sample.txt'
            self.shell.record_file(a, 'tafel', '已导入', [Path(temp) / 'plot.png'])
            self.shell.record_file(a.parent / '.' / a.name, 'tafel', '已完成')
            self.shell.record_file(a, 'tafel', None, [Path(temp) / 'plot.png', Path(temp) / 'table.xlsx'])
            self.shell.record_file(b, '', '待确认')
            self.assertEqual(len(self.shell.records), 2)
            self.assertEqual(self.shell.records[0]['status'], '已完成')
            self.assertEqual(self.shell.records[0]['outputs'], (str(Path(temp) / 'plot.png'), str(Path(temp) / 'table.xlsx')))
            self.shell.show_page('files')
            self.shell.file_table.selectRow(0)
            self.assertIn('plot.png', self.shell.file_details.toPlainText())
            self.shell.file_table.cellWidget(0, 6).click()
            self.assertEqual(self.host.calls[-1], ('open', str(a), 'tafel'))

    def test_template_routing(self):
        self.shell._aurbach_template()
        self.assertEqual(self.shell.current_page, 'aurbach')
        self.assertEqual(self.host.calls[-1], 'aurbach settings')
        self.shell._tafel_template()
        self.assertEqual(self.shell.current_page, 'tafel')
        self.assertEqual(self.host.calls[-1], 'tafel settings')


if __name__ == '__main__':
    unittest.main()
