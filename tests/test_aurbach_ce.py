from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
import pandas as pd

from aurbach_ce import AurbachError, ProgramStep, _read_program, process_ndax


class AurbachComputationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "test.ndax"
        self.source.touch()
        self.program = [
            ProgramStep(1, 4, None, 120, None, None, None),
            ProgramStep(2, 2, 1, 3600, None, None, None),
            ProgramStep(3, 1, 1, None, 1.0, None, None),
            ProgramStep(4, 2, 1, 3600, None, None, None),
            ProgramStep(5, 4, None, 60, None, None, None),
            ProgramStep(6, 1, 1, 1800, None, None, None),
            ProgramStep(7, 2, 1, 1800, None, None, None),
            ProgramStep(8, 5, None, None, None, 5, 2),
            ProgramStep(9, 1, 1, None, 1.0, None, None),
        ]
        steps = [
            (1, "Rest", 120, 0, 1.8),
            (2, "CC_DChg", 3600, 1.0, -0.1),
            (3, "CC_Chg", 3400, 0.92, 1.0),
            (4, "CC_DChg", 3600, 1.0, -0.1),
            (5, "Rest", 60, 0, -0.02),
            (6, "CC_Chg", 1800, 0.5, 0.03),
            (7, "CC_DChg", 1800, 0.5, -0.03),
            (5, "Rest", 60, 0, -0.02),
            (6, "CC_Chg", 1800, 0.5, 0.03),
            (7, "CC_DChg", 1800, 0.5, -0.03),
            (9, "CC_Chg", 3200, 0.9, 1.0),
        ]
        clock = 0
        rows = []
        for number, (program, status, duration, capacity, voltage) in enumerate(steps, 1):
            change = int(status == "CC_Chg") - int(status == "CC_DChg")
            rows.append((number, program, status, 0, voltage, change, 0, 0, clock))
            rows.append((number, program, status, duration, voltage, change,
                         capacity if change > 0 else 0, capacity if change < 0 else 0, clock + duration))
            clock += duration + 1
        self.frame = pd.DataFrame(rows, columns=[
            "Step", "Step_Index", "Status", "Time", "Voltage", "Current(mA)",
            "Charge_Capacity(mAh)", "Discharge_Capacity(mAh)", "Timestamp",
        ])
        self.frame["Timestamp"] = pd.to_datetime(self.frame["Timestamp"], unit="s", utc=True)
        self.frame["Index"] = np.arange(len(self.frame)) + 1

    def _process(self):
        with patch("aurbach_ce._read_program", return_value=self.program), patch(
            "NewareNDA.read", return_value=self.frame
        ):
            return process_ndax(self.source)

    def test_reads_chinese_step_xml_in_neware_encodings(self):
        xml = ('<root><config><Step_Info><Step Step_ID="1" Step_Type="4">'
               '<Name>初始搁置</Name></Step></Step_Info></config></root>')
        cases = (("GBK", "gbk"), (None, "gbk"), ("GB18030", "gb18030"),
                 ("UTF-16", "utf-16"), ("UTF-8", "utf-8"))
        for declaration, codec in cases:
            with self.subTest(declaration=declaration, codec=codec):
                header = f'<?xml version="1.0" encoding="{declaration}"?>' if declaration else ""
                with ZipFile(self.source, "w") as archive:
                    archive.writestr("Step.xml", (header + xml).encode(codec))
                self.assertEqual(_read_program(self.source), [ProgramStep(1, 4, None, None, None, None, None)])

    def test_only_leading_rest_is_removed_and_nominal_capacity_is_used(self) -> None:
        result = self._process()
        self.assertEqual(result.removed_rows, 2)
        self.assertEqual(result.initial_rest_step_s, 120)
        self.assertEqual(result.removed_rest_s, 121)
        self.assertEqual(result.later_rest_rows, 4)
        self.assertEqual(result.time_s[0], 0)
        np.testing.assert_array_equal(result.time_s[:4], [0, 3600, 3601, 7001])
        self.assertEqual(result.cycles, 2)
        self.assertEqual(result.qt_mah, 1.0)
        self.assertEqual(result.qc_mah, 0.5)
        self.assertEqual(result.qs_mah, 0.9)
        self.assertEqual((result.qt_program_step, result.qc_program_step, result.qs_program_step), (4, 7, 9))
        self.assertEqual((result.qc_strip_program_step, result.qc_target_s, result.qs_cutoff_v), (6, 1800, 1.0))
        self.assertAlmostEqual(result.ce_percent, 95)
        self.assertEqual(result.roles[2], "Conditioning")
        self.assertEqual(result.roles[4], "Li reservoir (QT)")

    def test_rejects_final_strip_that_did_not_reach_cutoff(self) -> None:
        self.frame.loc[self.frame.index[-1], "Voltage"] = 0.15
        with self.assertRaisesRegex(AurbachError, "截止电压"):
            self._process()

    def test_rejects_incomplete_cycling_step(self) -> None:
        self.frame.loc[self.frame.index[-3], "Discharge_Capacity(mAh)"] = 0.31
        with self.assertRaisesRegex(AurbachError, "设定时间或容量"):
            self._process()


if __name__ == "__main__":
    unittest.main()
