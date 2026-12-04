import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PyQt6.QtCore import QEventLoop, QTimer, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QDialog, QPushButton, QScrollArea
from tafel_analyzer import (QApplication, ParsedData, TafelError, TafelMainWindow,
                            automatic_tafel_ranges, load_chi_file, analyse_tafel)


class AutomaticOriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_synthetic_signed_branches_and_insufficient_branch(self):
        data = load_chi_file(Path(__file__).resolve().parents[1] / 'samples' / 'synthetic_chi_case1.txt')
        cathode, anode = automatic_tafel_ranges(data, 1.13)
        result = analyse_tafel(data, 1.13, cathode, anode)
        self.assertLess(result.cathodic.slope, 0)
        self.assertGreater(result.anodic.slope, 0)
        self.assertGreaterEqual(result.cathodic.r_squared, 0.98)
        inverted = ParsedData(data.potentials_v, -data.currents_a, 'inverted')
        self.assertEqual((cathode, anode), automatic_tafel_ranges(inverted, 1.13))
        one_branch = ParsedData(data.potentials_v, -np.abs(data.currents_a), 'one branch')
        with self.assertRaisesRegex(TafelError, '自动拟合失败'):
            automatic_tafel_ranges(one_branch, 1.13)

    def test_one_click_passes_fit_and_area_to_worker(self):
        data = load_chi_file(Path(__file__).resolve().parents[1] / 'samples' / 'synthetic_chi_case1.txt')
        window = TafelMainWindow()
        window.load_parsed_data(data)
        window.area_input.setValue(2.0)
        received = []
        def exporter(destination, source, result, *, area_cm2, sample_name):
            received.append((destination, source, result, area_cm2))
            return destination, destination.with_suffix('.png')
        backend = types.ModuleType('tafel_origin_export')
        backend.export_origin_project = exporter
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {'tafel_origin_export': backend}), \
             patch('tafel_analyzer.QFileDialog.getSaveFileName', return_value=(str(Path(directory) / 'result.opju'), '')):
            window._origin_export_succeeded = lambda project, preview: None
            window.export_origin_automatic()
            worker = window._origin_worker
            self.assertIsNotNone(worker)
            loop = QEventLoop()
            worker.finished.connect(loop.quit)
            QTimer.singleShot(10000, loop.quit)
            loop.exec()
            self.app.processEvents()
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0][3], 2.0)
            self.assertIs(received[0][1], data)
            self.assertIs(received[0][2], window.current_result)
            self.assertTrue(window.origin_export_button.isEnabled())
        window._project_dirty = False
        window.close()


    def test_existing_manual_fit_is_exported_unchanged(self):
        data = load_chi_file(Path(__file__).resolve().parents[1] / 'samples' / 'synthetic_chi_case1.txt')
        window = TafelMainWindow()
        window.load_parsed_data(data)
        for control, value in zip((window.cathodic_low, window.cathodic_high, window.anodic_low, window.anodic_high), (-0.06, -0.03, 0.03, 0.06)):
            control.setValue(value)
        window.calculate()
        manual = window.current_result
        received = []
        def exporter(destination, source, result, *, area_cm2, sample_name):
            received.append(result)
            return destination, destination.with_suffix('.png')
        backend = types.ModuleType('tafel_origin_export')
        backend.export_origin_project = exporter
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {'tafel_origin_export': backend}), \
             patch('tafel_analyzer.QFileDialog.getSaveFileName', return_value=(str(Path(directory) / 'result.opju'), '')), \
             patch('tafel_analyzer.automatic_tafel_ranges', side_effect=AssertionError('manual fit was overwritten')):
            window._origin_export_succeeded = lambda project, preview: None
            window.export_origin_automatic()
            loop = QEventLoop()
            window._origin_worker.finished.connect(loop.quit)
            QTimer.singleShot(10000, loop.quit)
            loop.exec()
            self.app.processEvents()
            self.assertEqual(received, [manual])
            self.assertIs(window.current_result, manual)
        window._project_dirty = False
        window.close()


    def test_combined_preview_fits_screen_and_can_show_original(self):
        window = TafelMainWindow()
        original = QPixmap(2800, 1200)
        original.fill(Qt.GlobalColor.white)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'combined.png'
            self.assertTrue(original.save(str(path)))
            observed = {}
            def inspect_dialog(dialog):
                image = dialog.findChild(QScrollArea).widget()
                observed['initial'] = image.pixmap().size()
                button = next(button for button in dialog.findChildren(QPushButton) if button.text() == '原始尺寸')
                button.click()
                observed['actual'] = image.pixmap().size()
                return 0
            with patch.object(QDialog, 'exec', inspect_dialog):
                window._origin_export_succeeded('sample.opju', str(path))
            self.assertLess(observed['initial'].width(), 2800)
            self.assertEqual((observed['actual'].width(), observed['actual'].height()), (2800, 1200))
        window.close()


if __name__ == '__main__':
    unittest.main()
