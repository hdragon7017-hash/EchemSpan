import tempfile
import unittest
from pathlib import Path
from struct import pack
from unittest.mock import patch
from zipfile import ZipFile

import pandas as pd
from openpyxl import Workbook

from long_cycle_ce import (
    CEError, CESample, Cycle, _ProgramStep, _program, formal_cycles, read_sample,
)


class LongCycleCETests(unittest.TestCase):
    def test_excel_percent_format_defines_numeric_scaling(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cycles.xlsx"
            book = Workbook()
            book.active.append(["循环号", "库仑效率 (%)"])
            book.active.append([1, 0.993])
            book.active["B2"].number_format = "0.00%"
            book.active.append([2, 0.7])
            book.save(path)
            book.close()
            sample = read_sample(path)
            self.assertEqual([cycle.ce_percent for cycle in sample.cycles], [99.3, 0.7])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def _sample(self, cycles):
        return CESample(self.root / "x.csv", tuple(cycles), None, "", None, None, None, "")

    def _cycle(self, number, ce=90, issue=""):
        return Cycle(number, 1, 2, 1.0, None if ce is None else ce / 100, ce, issue)

    def _program(self):
        return (
            _ProgramStep(1, 4, None, 2, None, None, None),
            _ProgramStep(2, 2, 1.0, 10.0, None, None, None),
            _ProgramStep(3, 1, 1.0, None, 1.0, None, None),
            _ProgramStep(4, 5, None, None, None, 1, 10),
            _ProgramStep(5, 6, None, None, None, None, None),
        )

    def _frame(self, records):
        rows = []
        index = 0
        for number, program, status, cycle, duration, end_v, capacity in records:
            for time, voltage, q in [(0.0, 0.1, 0.0), (duration, end_v, capacity)]:
                index += 1
                rows.append({
                    "Index": index, "Cycle": cycle, "Step": number, "Step_Index": program,
                    "Status": status, "Time": time, "Voltage": voltage,
                    "Current(mA)": -1.0 if status == "CC_DChg" else 1.0,
                    "Charge_Capacity(mAh)": q if status == "CC_Chg" else 0.0,
                    "Discharge_Capacity(mAh)": q if status == "CC_DChg" else 0.0,
                })
        return pd.DataFrame(rows)

    def _ndax(self, records):
        source = self.root / "case.ndax"
        source.touch(exist_ok=True)
        with patch("long_cycle_ce._program", return_value=self._program()), patch(
            "NewareNDA.read", return_value=self._frame(records)
        ):
            return read_sample(source)

    def test_no_activation_and_incomplete_last_cycle(self):
        sample = self._ndax([
            (1, 2, "CC_DChg", 5, 10, -0.1, 1),
            (2, 3, "CC_Chg", 5, 8, 1.0, 0.91),
            (3, 2, "CC_DChg", 6, 3, -0.1, 0.3),
        ])
        self.assertEqual(sample.activation_count, 0)
        self.assertEqual(sample.planned_cycles, 10)
        self.assertAlmostEqual(sample.cycles[0].ce_percent, 91)
        self.assertEqual(sample.cycles[0].instrument_cycle, 5)
        self.assertIsNone(sample.cycles[-1].ce_percent)
        self.assertIn("缺少剥离", sample.cycles[-1].issue)
        self.assertEqual([n for n, _ in formal_cycles(sample, 0)], [1, 2])

    def test_stripping_requires_cutoff_and_zero_completed_is_preserved(self):
        sample = self._ndax([
            (1, 2, "CC_DChg", 2, 10, -0.1, 1),
            (2, 3, "CC_Chg", 2, 3, 0.5, 2),
            (3, 2, "CC_DChg", 3, 10, -0.1, 1),
            (4, 3, "CC_Chg", 3, 1, 1.0, 0),
        ])
        self.assertIsNone(sample.cycles[0].ce_percent)
        self.assertIn("截止电压", sample.cycles[0].issue)
        self.assertEqual(sample.cycles[1].ce_percent, 0)

    def test_above_100_is_flagged_and_retained(self):
        sample = self._ndax([
            (1, 2, "CC_DChg", 2, 10, -0.1, 1),
            (2, 3, "CC_Chg", 2, 3, 1.0, 1.2),
        ])
        self.assertAlmostEqual(sample.cycles[0].ce_percent, 120)
        self.assertIn("大于 100%", sample.cycles[0].issue)

    def test_formal_numbering_keeps_gaps_and_rebuilds_resets(self):
        sample = self._sample([self._cycle(4), self._cycle(5), self._cycle(5), self._cycle(7, None)])
        formal = formal_cycles(sample, 2)
        self.assertEqual([n for n, _ in formal], [1, 3])
        self.assertIsNone(formal[1][1].ce_percent)
        reset = self._sample([self._cycle(10), self._cycle(11), self._cycle(1)])
        self.assertEqual([n for n, _ in formal_cycles(reset, 0)], [1, 2, 3])
        with self.assertRaises(CEError):
            formal_cycles(sample, 10)

    def test_unmatched_step_before_loop_keeps_activation_unresolved(self):
        source = self.root / "extra.ndax"
        source.touch()
        program = (
            _ProgramStep(1, 2, 1.0, 10, None, None, None),
            _ProgramStep(2, 4, None, 2, None, None, None),
            _ProgramStep(3, 2, 1.0, 10, None, None, None),
            _ProgramStep(4, 1, 1.0, None, 1, None, None),
            _ProgramStep(5, 5, None, None, None, 2, 10),
        )
        frame = self._frame([
            (1, 1, "CC_DChg", 1, 10, -0.1, 1),
            (2, 3, "CC_DChg", 2, 10, -0.1, 1),
            (3, 4, "CC_Chg", 2, 3, 1, 0.9),
        ])
        with patch("long_cycle_ce._program", return_value=program), patch("NewareNDA.read", return_value=frame):
            sample = read_sample(source)
        self.assertIsNone(sample.activation_count)
        self.assertIn("缺少剥离", sample.cycles[0].issue)
        self.assertAlmostEqual(sample.cycles[1].ce_percent, 90)

    def test_csv_capacity_units_and_gap(self):
        source = self.root / "export.csv"
        source.write_text(
            "导出循环汇总\n循环序号,充电容量(mAh),放电容量(mAh),库仑效率(%)\n"
            "5,0.95,1.00,95\n7,0,1.00,0\n8,1.2,1,120\n",
            encoding="utf-8-sig",
        )
        sample = read_sample(source)
        self.assertIsNone(sample.activation_count)
        self.assertEqual([n for n, _ in formal_cycles(sample, 0)], [1, 3, 4])
        self.assertEqual([c.ce_percent for c in sample.cycles], [95, 0, 120])
        self.assertIn("大于 100%", sample.cycles[-1].issue)

    def test_excel_charge_and_discharge_conversion(self):
        source = self.root / "export.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "Cycle summary"
        sheet.append(["Cycle Number", "Charge Capacity (Ah)", "Discharge Capacity (uAh)"])
        sheet.append([1, 0.0009, 1000])
        extra = book.create_sheet("Metadata")
        extra.append(["Device", "Comments"])
        extra.append(["Cycler", "unrelated information"])
        book.save(source)
        book.close()
        sample = read_sample(source)
        self.assertAlmostEqual(sample.cycles[0].deposition_mah, 1)
        self.assertAlmostEqual(sample.cycles[0].stripping_mah, .9)
        self.assertAlmostEqual(sample.cycles[0].ce_percent, 90)
        self.assertIn("Cycle summary", sample.program_summary)

    def test_multiple_cycle_sheets_are_reported(self):
        source = self.root / "multiple.xlsx"
        book = Workbook()
        for sheet in (book.active, book.create_sheet()):
            sheet.append(["循环序号", "库仑效率(%)"])
            sheet.append([1, 99])
        book.save(source)
        book.close()
        with self.assertRaisesRegex(CEError, "多个循环汇总"):
            read_sample(source)

    def test_explicit_efficiency_does_not_guess_fraction(self):
        source = self.root / "summary.csv"
        source.write_text("Cycle,CE (%)\n1,0.95\n2,101%\n", encoding="utf-16")
        sample = read_sample(source)
        self.assertEqual(sample.cycles[0].ce_percent, 0.95)
        self.assertEqual(sample.cycles[1].ce_percent, 101)
        self.assertIn("大于 100%", sample.cycles[1].issue)

    def test_ambiguous_units_and_bare_efficiency_are_rejected(self):
        source = self.root / "ambiguous.csv"
        for header in [
            "循环序号,充电容量,放电容量",
            "循环序号,效率",
            "循环序号,充电容量(mAh/cm2),放电容量(mAh/cm2)",
        ]:
            source.write_text(header + "\n1,1,1\n", encoding="utf-8")
            with self.subTest(header=header), self.assertRaises(CEError):
                read_sample(source)

    def test_native_cex_has_actionable_error(self):
        source = self.root / "sample.cex"
        source.write_bytes(b"binary")
        with self.assertRaisesRegex(CEError, "蓝电官方软件"):
            read_sample(source)

    def test_native_cex_pairs_after_activation_and_retains_profiles(self):
        from cycle_profiles import read_profiles

        header = bytearray(64)
        header[:8] = bytes.fromhex("10 11 09 88 01 00 04 00")
        header[24:28] = bytes.fromhex("05 e0 0a c0")
        payload = bytearray(header)
        clock = 0

        def branch(cycle, step, plating, current_range, voltage):
            nonlocal clock
            mode = 2 if plating else 3
            payload.extend(pack("<IIII", 0xFFFFCCCC, 0x44, int(plating), cycle << 16 | 0x8000 | step))
            payload.extend(pack("<IIII", 0xFFFFCCCC, 0x22, current_range << 8 | mode, 0))
            current_ma = 1 if current_range == 5 else 10
            tick = (9_000 if plating else 8_100) * (10 if current_range == 5 else 1)
            for index in range(5):
                capacity_ah = current_ma * index * tick / 100 / 3600 / 1000
                payload.extend(pack("<Ihhff", clock + index * tick, voltage,
                                    -32256 if plating else 32256, capacity_ah, 0))
            clock += 4 * tick + 1

        for cycle in range(6):
            activation = cycle < 3
            branch(cycle, 3 if activation else 8, True, 5 if activation else 4, 64 if activation else -100)
            branch(cycle + 1, 5 if activation else 10, False, 5 if activation else 4, 6451)
        source = self.root / "native.cex"
        source.write_bytes(payload)

        sample = read_sample(source)
        self.assertEqual(sample.activation_count, 3)
        self.assertEqual(sample.current_ma, 10)
        formal = formal_cycles(sample, sample.activation_count)
        self.assertEqual([cycle.instrument_cycle for _, cycle in formal], [4, 5, 6])
        self.assertAlmostEqual(formal[0][1].ce_percent, 90, places=4)
        self.assertIsNone(formal[-1][1].ce_percent)
        profiles = read_profiles(source, cycles=(1,))
        self.assertAlmostEqual(profiles.curves[0].stripping.voltage_v[-1], 1., places=3)
        self.assertLess(profiles.curves[0].plating.voltage_v[-1], 0.)
        self.assertAlmostEqual(profiles.curves[0].plating.capacity_mah[-1], 1., places=6)

    def test_step_xml_encodings(self):
        source = self.root / "program.ndax"
        for encoding, declared in (("utf-8", "UTF-8"), ("utf-16", "UTF-16"), ("gb18030", "GB2312")):
            data = (f'<?xml version="1.0" encoding="{declared}"?>'
                    '<root><config><Step_Info><Step1 Step_ID="1" Step_Type="4">'
                    '<Limit><Main><Time Value="120000"/></Main></Limit>'
                    '<Note>测试</Note></Step1></Step_Info></config></root>')
            with self.subTest(encoding=encoding):
                with ZipFile(source, "w") as archive:
                    archive.writestr("Step.xml", data.encode(encoding))
                self.assertEqual(_program(source)[0].duration_s, 120)


if __name__ == "__main__":
    unittest.main()
