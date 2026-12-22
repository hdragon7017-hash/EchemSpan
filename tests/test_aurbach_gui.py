import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication
from aurbach_gui import AurbachDialog
from tafel_analyzer import TafelMainWindow


class AurbachGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_main_menu_exposes_workflow(self):
        window = TafelMainWindow()
        self.assertEqual(window.aurbach_action.text(), 'Aurbach CE…')
        window.close()

    def test_worker_passes_inputs_and_displays_output(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source, template = folder / 'sample.ndax', folder / 'reference.otpu'
            source.write_bytes(b'not touched')
            template.write_bytes(b'template')
            destination, preview = folder / 'result.opju', folder / 'result.png'
            observed = {}
            result = types.SimpleNamespace(
                ce_percent=99.38, cycles=10, removed_rest_s=120.0, duration_h=64.0,
                qt_mah=3.390609, qt_program_step=6, qc_mah=1.13, qc_program_step=10,
                qs_mah=3.300030, qs_program_step=12, qs_cutoff_v=1.0,
            )
            def process(path):
                observed['source'] = path
                return result
            def export(path, parsed, *, sample_name, template, area_cm2, overwrite):
                self.assertFalse(overwrite)
                observed.update(destination=path, result=parsed, sample=sample_name, template=template, area=area_cm2)
                preview.write_bytes(b'preview')
                return path, preview
            backend = types.ModuleType('aurbach_ce')
            backend.process_ndax, backend.export_origin_project = process, export
            dialog = AurbachDialog()
            dialog.source_input.setText(str(source))
            dialog.template_input.setText(str(template))
            dialog.destination_input.setText(str(destination))
            dialog.sample_input.setText('Cu')
            dialog.area_input.setText('1.13')
            with patch.dict(sys.modules, {'aurbach_ce': backend}):
                dialog.start_export()
                self.assertIsNotNone(dialog.worker)
                loop = QEventLoop()
                dialog.worker.finished.connect(loop.quit)
                QTimer.singleShot(10000, loop.quit)
                loop.exec()
                self.app.processEvents()
            self.assertEqual(observed['source'], source)
            self.assertEqual(observed['destination'], destination)
            self.assertEqual(observed['sample'], 'Cu')
            self.assertEqual(observed['template'], template)
            self.assertEqual(observed['area'], 1.13)
            self.assertIs(observed['result'], result)
            self.assertIn('99.3800%', dialog.status.text())
            self.assertIn('工步 10，设定', dialog.status.text())
            self.assertIn('工步 12，实测至 1 V', dialog.status.text())
            self.assertIn(str(destination), dialog.status.text())
            self.assertTrue(dialog.preview_button.isEnabled())
            self.assertEqual(source.read_bytes(), b'not touched')
            dialog.close()

    def test_invalid_area_and_declined_overwrite_do_not_start_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / 'sample.ndax'
            source.write_bytes(b'input')
            dest = folder / 'result.opju'
            dialog = AurbachDialog()
            errors = []
            dialog._error = errors.append
            dialog.source_input.setText(str(source))
            dialog.destination_input.setText(str(dest))
            dialog.area_input.setText('nan')
            dialog.start_export()
            self.assertIsNone(dialog.worker)
            self.assertIn('面积', errors[-1])
            dialog.area_input.clear()
            dest.with_suffix('.png').write_bytes(b'existing')
            with patch("aurbach_gui.confirm_origin_output", return_value=None) as confirm:
                dialog.start_export()
            self.assertIsNone(dialog.worker)
            confirm.assert_called_once_with(dialog, dest)
            self.assertEqual(dest.with_suffix('.png').read_bytes(), b'existing')
            dialog.close()

    def test_reject_while_exporting_is_blocked(self):
        dialog = AurbachDialog()
        messages = []
        dialog._error = messages.append
        dialog.worker = object()
        dialog.reject()
        self.assertIn('等待', messages[-1])
        self.assertIsNotNone(dialog.worker)
        dialog.worker = None
        dialog.close()


if __name__ == '__main__':
    unittest.main()
