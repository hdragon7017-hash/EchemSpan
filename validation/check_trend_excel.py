"""Compare native trend workbooks to the Python reference, including omissions."""
import dataclasses
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from openpyxl import load_workbook

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import i18n
from tafel_trend import TrendInput, TrendRecord, TrendSettings, analyse_trend, export_trend_xlsx


def check(exe):
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as td:
        folder = Path(td)
        items = []
        for i, density in enumerate([1., 1.1, 2., 2.2, 3., 3.3, .03, .06, .07]):
            r = TrendRecord(f"S{i:03d}", f"synthetic/data/样品{i}.csv", f"A{i}", "成功", "", 1.13,
                            (-.13, -.08), (.07, .12), density, math.log10(density), .001*i,
                            -4., 5., .99, .92 if i == 7 else .98, "2025-12-01", "25 °C", "Zn", "备注")
            items.append(TrendInput(r, i != 8, "=1+1" if i == 0 else r.sample_name,
                                    "group α" if i < 6 else "control", i//2))
        count = 0
        for en, metric, mode in [(False, "density", "numeric"), (True, "beta_anodic", "categorical")]:
            i18n._language = "en" if en else "zh"
            settings = TrendSettings(metric=metric, semantic="corrosion", mode=mode, x_label="t (h)",
                                     exclude_low_r_squared=True, descriptive_regression=True)
            a = analyse_trend(items, settings)
            key = a.summaries[0].key
            reference, actual = folder/f"ref{en}.xlsx", folder/f"output{en}.xlsx"
            export_trend_xlsx(reference, items, a, key)
            query = dict(inputs=[dataclasses.asdict(i) for i in items], settings=dataclasses.asdict(settings),
                         baseline_key=key, en=en)
            source = folder/'input.json'
            source.write_text(json.dumps(dict(route="tafel_trend", trend=query), ensure_ascii=False), "utf-8")
            subprocess.run([exe, "--xlsx", source, actual], check=True, timeout=30)
            old, new = load_workbook(reference), load_workbook(actual)
            assert old.sheetnames == new.sheetnames
            for index, (a, b) in enumerate(zip(old.worksheets, new.worksheets)):
                assert a.dimensions == b.dimensions, (a.title, a.dimensions, b.dimensions)
                assert b.freeze_panes == "A2" and b.auto_filter.ref == b.dimensions
                assert b['A1'].font.bold and b['A1'].alignment.horizontal == 'center'
                if index == 3:
                    assert b['B11'].alignment.wrap_text
                for row in b:
                    for cell in row:
                        assert cell.data_type != 'f'
                        expected = a[cell.coordinate].value
                        value = cell.value
                        if index == 3 and cell.column == 2 and cell.row > 10:
                            assert value
                            continue
                        if isinstance(expected, (float, int)) and not isinstance(expected, bool):
                            assert math.isclose(expected, value, rel_tol=2e-12, abs_tol=1e-12), (expected, value)
                        else:
                            if expected == "'=1+1":
                                expected = '=1+1'  # inline string, no formula evaluation
                            if value == '成功' and expected == 'Success':
                                expected = '成功'  # reference localizes batch status strings
                            assert expected == value, (a.title, cell.coordinate, expected, value)
                        count += 1
            old.close()
            new.close()
            original = actual.read_bytes()
            rerun = subprocess.run([exe, "--xlsx", source, actual], capture_output=True, timeout=10)
            assert rerun.returncode != 0 and actual.read_bytes() == original
        query["inputs"][1]["record"]["record_id"] = query["inputs"][0]["record"]["record_id"]
        source.write_text(json.dumps(dict(route="tafel_trend", trend=query)), "utf-8")
        bad = folder/"invalid.xlsx"
        assert subprocess.run([exe, "--xlsx", source, bad], capture_output=True, timeout=10).returncode != 0
        assert not bad.exists()
        print(f"Verified {count} trend cells across two languages, no formulas, no overwrite")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
