import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cycle_profiles_origin import (
    CycleProfileExportError, _points, _set_graph_labels, _set_limits, _write_audit,
    _write_curve_sheet, cycle_label, export_cycle_profiles, profile_color,
)


class Branch:
    def __init__(self, step, capacity, voltage):
        self.step_number = step
        self.capacity_mah = capacity
        self.voltage_v = voltage

    def areal_capacity(self, area):
        return [value / area for value in self.capacity_mah]


class Cycle:
    def __init__(self, number):
        self.cycle_number = number
        self.instrument_cycle = number + 5
        self.plating = Branch(2 * number, [0, .5, 1], [.1, .08, .07])
        self.stripping = Branch(2 * number + 1, [0, .4, .8], [.2, .25, 1])
        self.ce_percent = 80
        self.issue = ""


class Analysis:
    source = Path("source.ndax")
    diameter_mm = 12
    area_cm2 = 1
    activation_count = 5
    onset = 100
    endpoint = 110
    current_density = .5
    capacity_density = 1
    curves = (Cycle(1), Cycle(11), Cycle(22))


class Sheet:
    def __init__(self):
        self.name = ""
        self.cols = {}

    def from_list(self, index, values, **kwargs):
        self.cols[index] = (list(values), kwargs)


class Book:
    def __init__(self):
        self.sheets = [Sheet()]

    def __getitem__(self, index):
        return self.sheets[index]

    def add_sheet(self, name):
        result = Sheet()
        result.name = name
        self.sheets.append(result)
        return result


class ProfileExportTests(unittest.TestCase):
    def test_ordinals_and_branch_columns(self):
        self.assertEqual([cycle_label(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 111)],
                         ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "111th"])
        self.assertEqual(profile_color(0), "#97b4cd")
        book = Book()
        sheet = _write_curve_sheet(book, Analysis())
        self.assertEqual(sheet.cols[0][0], [0, .5, 1])
        self.assertEqual(sheet.cols[2][0], [0, .4, .8])
        self.assertEqual(sheet.cols[3][0], [.2, .25, 1])
        self.assertEqual(len(sheet.cols), 12)
        _write_audit(book, Analysis(), "Cu")
        audit = book.sheets[1]
        self.assertEqual(audit.cols[2][0][:6], ["Plating"] * 3 + ["Stripping"] * 3)
        self.assertEqual(audit.cols[5][0][:6], [0, .5, 1, 0, .4, .8])
        self.assertEqual(audit.cols[6][0][:6], [0, .5, 1, 0, .4, .8])
        meta = book.sheets[2]
        self.assertIn("Selected formal cycles", meta.cols[0][0])
        self.assertIn("1, 11, 22", meta.cols[1][0])

    def test_areal_capacity_uses_each_branch_own_origin(self):
        from cycle_profiles import VoltageBranch

        branch = VoltageBranch(4, (2.0, 2.25, 2.5), (.1, .2, .3))
        raw, normalized, voltage = _points(branch, .5)
        self.assertEqual(raw, [2.0, 2.25, 2.5])
        self.assertEqual(normalized, [0.0, .5, 1.0])
        self.assertEqual(voltage, [.1, .2, .3])

    def test_legend_names_one_line_per_cycle_and_axes_include_data(self):
        labels = {name: Mock(text="") for name in ("XB", "YL", "Legend", "Text", "Text1")}
        layer = Mock()
        layer.label.side_effect = labels.get
        _set_graph_labels(layer, Analysis(), "Cu")
        self.assertEqual(labels["Legend"].text.splitlines(),
                         [r"\l(1)\b( 1st)", r"\l(3)\b( 11th)", r"\l(5)\b( 22nd)"])
        self.assertIn("Cu", labels["Text1"].text)
        _set_limits(layer, Analysis())
        self.assertLessEqual(layer.xlim[0], -.05)
        self.assertGreaterEqual(layer.xlim[1], 1)
        self.assertLessEqual(layer.ylim[0], 0)
        self.assertGreaterEqual(layer.ylim[1], 1)

    def test_no_overwrite_and_atomic_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "template.otpu"
            template.touch()
            dest = root / "test.opju"
            preview = dest.with_suffix(".png")
            with patch("cycle_profiles_origin.DEFAULT_TEMPLATE", template):
                preview.write_bytes(b"keep")
                with self.assertRaises(CycleProfileExportError):
                    export_cycle_profiles(dest, Analysis())
                self.assertEqual(preview.read_bytes(), b"keep")
                preview.unlink()

                def fail(project, picture, result, sample):
                    project.write_bytes(b"partial")
                    raise OSError("failed")

                with patch("cycle_profiles_origin._write_origin", side_effect=fail):
                    with self.assertRaises(CycleProfileExportError):
                        export_cycle_profiles(dest, Analysis())
                self.assertFalse(dest.exists())
                self.assertFalse(preview.exists())

                def write(project, picture, result, sample):
                    project.write_bytes(b"project")
                    picture.write_bytes(b"png")

                with patch("cycle_profiles_origin._write_origin", side_effect=write):
                    result = export_cycle_profiles(dest, Analysis(), sample_name="Cu")
                self.assertEqual(result, (dest.resolve(), preview.resolve()))
                self.assertEqual(dest.read_bytes(), b"project")
                self.assertEqual(preview.read_bytes(), b"png")

    def test_rejects_mismatched_and_nonfinite_profile(self):
        bad = Analysis()
        bad.curves = (Cycle(1),)
        bad.curves[0].plating.voltage_v = [math.nan, 1]
        with TemporaryDirectory() as directory:
            template = Path(directory) / "template.otpu"
            template.touch()
            with patch("cycle_profiles_origin.DEFAULT_TEMPLATE", template):
                with self.assertRaises(CycleProfileExportError):
                    export_cycle_profiles(Path(directory) / "test.opju", bad)


if __name__ == "__main__":
    unittest.main()
