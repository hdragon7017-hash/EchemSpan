import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from electrochem_import import ImportMethod as M, classify_import


class ImportClassificationTests(unittest.TestCase):
    def test_explicit_names_and_ascii_boundaries(self):
        cases = {
            'Cu-Tafel.TXT': M.TAFEL,
            'Taffel数据.csv': M.TAFEL,
            '铜箔-塔菲尔.txt': M.TAFEL,
            '铜箔ACE-1.NDAX': M.AURBACH_CE,
            'sample_Aurbach-CE.ndax': M.AURBACH_CE,
            'Sample-0.5mA-CE.ndax': M.LONG_CYCLE_CE,
            'Sample-2mACE.ndax': M.LONG_CYCLE_CE,
            'Sample-0.5mA-CE.cex': M.LONG_CYCLE_CE,
            '样品-对称倍率.ndax': M.SYMMETRIC_RATE,
            'Li-Li-symmetric-rate.CEX': M.SYMMETRIC_RATE,
            '02_对称电池/倍率性能/样品.ndax': M.SYMMETRIC_RATE,
            '样品-0.5对称.ndax': M.SYMMETRIC,
            '03_全电池/倍率性能/样品.ndax': M.FULL_RATE,
            'Sample-LFP-0.5C.cex': M.FULL_CYCLING,
            'LFP-CV.ndax': M.CONFIRM_AURBACH_CE,
            '循环效率.xlsx': M.LONG_CYCLE_CE,
            'interface.ndax': M.CONFIRM_AURBACH_CE,
            'acetate.ndax': M.CONFIRM_AURBACH_CE,
            'Cu_Tafel.ndax': M.CONFIRM_AURBACH_CE,
            'sample_ACE.csv': M.CONFIRM_TAFEL,
            'Tafel_CV.txt': M.CONFIRM_TAFEL,
            'Aurbach_EIS.ndax': M.CONFIRM_AURBACH_CE,
            'not-data.opju': M.UNSUPPORTED,
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(classify_import(name), expected)

    def test_generic_text_header_and_conflicting_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for filename, encoding in [('data.txt', 'utf-8'), ('样品.csv', 'gb18030')]:
                path = root / filename
                path.write_bytes('样品\nPotential/V, Current/A, log(i/A)\n0.1, 0.01, -2\n'.encode(encoding))
                self.assertEqual(classify_import(path), M.TAFEL)
            for name in ('EIS-data.txt', 'Cu_CV.csv', 'Cu-LSV.txt', 'Cu_GCD.txt', 'Cu-充放电.csv'):
                path = root / name
                path.write_text('Potential/V, Current/A\n', encoding='utf-8')
                self.assertEqual(classify_import(path), M.CONFIRM_TAFEL)
            ambiguous = root / 'unknown.txt'
            ambiguous.write_text('CV scan\nPotential/V, Current/A\n', encoding='utf-8')
            self.assertEqual(classify_import(ambiguous), M.CONFIRM_TAFEL)
            ambiguous.write_text('Potential/mV, Current/A\n', encoding='utf-8')
            self.assertEqual(classify_import(ambiguous), M.CONFIRM_TAFEL)
            ambiguous.write_text('Potential/V, log(Current/A)\n', encoding='utf-8')
            # A current label embedded inside a function is not a raw column.
            self.assertEqual(classify_import(ambiguous), M.CONFIRM_TAFEL)
            self.assertEqual(classify_import(root / 'missing.csv'), M.CONFIRM_TAFEL)

    def test_bounded_header_and_no_binary_or_unsupported_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.txt'
            path.write_text('x' * (16 * 1024) + '\nPotential/V, Current/A\n', encoding='utf-8')
            self.assertEqual(classify_import(path), M.CONFIRM_TAFEL)
            with patch.object(Path, 'open', side_effect=AssertionError('unexpected read')):
                self.assertEqual(classify_import('generic.ndax'), M.CONFIRM_AURBACH_CE)
                self.assertEqual(classify_import('ACE.ndax'), M.AURBACH_CE)
                self.assertEqual(classify_import('generic.opju'), M.UNSUPPORTED)
                self.assertEqual(classify_import('Tafel.txt'), M.TAFEL)


if __name__ == '__main__':
    unittest.main()
