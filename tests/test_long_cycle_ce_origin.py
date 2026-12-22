import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from long_cycle_ce import Cycle
from long_cycle_ce_origin import (
    CEPlotSeries, CEExportError, _audit_rows, _set_legend_and_conditions, _valid_points, export_ce_origin,
)


def sample():
    activation = Cycle(5, 1, 2, .1, .09, 90, 'activation', 1, 2)
    a = Cycle(5, 3, 4, .5, .48, 96, '', 3, 4)
    b = Cycle(6, 5, 6, .5, 0, 0, '', 3, 4)
    c = Cycle(7, 7, 8, .5, None, None, 'incomplete', 3, 4)
    d = Cycle(8, 9, 10, .5, .6, 120, 'high', 3, 4)
    return CEPlotSeries('Sample A', Path('sample_a.ndax'), ((1,a),(2,b),(3,c),(4,d)), 3,
                        'reviewed', 2, 1, 'recorded', .5, .5, False, (activation,a,b,c,d))


class CEOriginTests(unittest.TestCase):
    def test_legend_keeps_input_order_and_binds_actual_plot_numbers(self):
        legend = SimpleNamespace(text="")
        layer = Mock()
        layer.label.side_effect = lambda name: legend if name == "Legend" else None
        original = sample()
        ranked = replace(original, name="Sample B", cutoff=6, current_density=.75, is_best=True)
        _set_legend_and_conditions(layer, [original, ranked], {1: 1, 0: 2})
        self.assertEqual(legend.text.splitlines(), [r"\l(2)\b( Sample A)", r"\l(1)\b( Sample B)"])

    def test_formal_number_mapping_and_unfiltered_audit(self):
        item = sample()
        rows = list(_audit_rows(item))
        self.assertEqual([n for n, _ in rows], [None, 1, 2, 3, 4])
        self.assertEqual(rows[0][1].instrument_cycle, rows[1][1].instrument_cycle)
        self.assertEqual(_valid_points(item, selected=True), ([1.0,2.0], [96,0]))
        self.assertEqual(_valid_points(item, selected=False), ([1.0,2.0,4.0], [96,0,120]))

    def test_no_replacement_and_atomic_staging(self):
        with tempfile.TemporaryDirectory() as td:
            project = Path(td) / 'test.opju'
            preview = project.with_suffix('.png')
            preview.write_bytes(b'keep')
            with self.assertRaises(CEExportError):
                export_ce_origin(project,[sample()])
            self.assertEqual(preview.read_bytes(),b'keep')
            preview.unlink()
            def writer(project, preview, series, template):
                project.write_bytes(b'project')
                preview.write_bytes(b'png')
            with patch('long_cycle_ce_origin._write_origin', side_effect=writer):
                result = export_ce_origin(project,[sample()])
            self.assertEqual(result,(project.resolve(),preview.resolve()))
            self.assertEqual(project.read_bytes(),b'project')
            self.assertEqual(preview.read_bytes(),b'png')


if __name__ == '__main__':
    unittest.main()
