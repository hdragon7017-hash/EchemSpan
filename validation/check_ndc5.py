"""Exercise single-record NDC 5 through the full-cell analysis entry point.

Usage: python -B validation/check_ndc5.py path/to/EchemSpan.exe
All inputs are synthetic and live only in a temporary directory under build/.
"""
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PAGE = 4096
SLOTS = 45
XML = b'''<root><config><Head_Info><SCQ Value="10000"/></Head_Info><Step_Info>
<Step Step_ID="2" Step_Type="2"><Limit><Main><Curr Value="1"/><Stop_Volt Value="30000"/></Main><Other/></Limit></Step>
<Step Step_ID="3" Step_Type="1"><Limit><Main><Curr Value="1"/><Stop_Volt Value="41000"/></Main><Other/></Limit></Step>
<Step Step_ID="4" Step_Type="5"><Limit><Main/><Other><Start_Step Value="2"/><Cycle_Count Value="3"/></Other></Limit></Step>
</Step_Info></config></root>'''


def fixture(path, bad_range=False):
    # Five complete branches and a final charge that stops below 4.1 V.
    # Each branch has 13 samples; the fourth crosses the 45-slot page boundary.
    data = bytearray(PAGE * 3)
    data[:4] = bytes((1, 0, 5, 0))
    specs = [(2, 0, 0.96, 4.0, 3.0, -100, .001),
             (1, 0, 1.20, 3.1, 4.1, 100, .01),
             (2, 1, 1.08, 4.0, 3.0, 10, .001),
             (1, 1, 1.20, 3.1, 4.1, -100, .001),
             (2, 2, 1.20, 4.0, 3.0, 100, .01),
             (1, 2, 0.60, 3.1, 3.8, 10, .001)]
    for branch, (status, cycle, capacity, v0, v1, current_range, multiplier) in enumerate(specs):
        for k in range(13):
            i = branch * 13 + k
            offset = PAGE * (1 + i // SLOTS) + 125 + (i % SLOTS) * 87
            data[offset + 7] = 0x55
            struct.pack_into('<IIBB', data, offset + 8, i + 1, cycle, 2 if status == 2 else 3, status)
            struct.pack_into('<Qii', data, offset + 23, k * 300000,
                             round((v0 + (v1 - v0) * k / 12) * 10000),
                             round((-1 if status == 2 else 1) / multiplier))
            raw_q = round((capacity * k / 12) * 3600 / multiplier)
            struct.pack_into('<qqqq', data, offset + 43,
                             raw_q if status == 1 else 0,
                             raw_q if status == 2 else 0, 0, 0)
            struct.pack_into('<HBBBBB', data, offset + 75, 2024, 1, 2, 3, 4, 5)
            struct.pack_into('<i', data, offset + 82,
                             123456789 if bad_range and i == 46 else current_range)
    with ZipFile(path, 'w') as archive:
        archive.writestr('Step.xml', XML)
        archive.writestr('data.ndc', data)


def run(exe, path, options):
    return subprocess.run([str(exe), '--analyze', 'full_cycling', str(path), json.dumps(options)],
                          cwd=ROOT, capture_output=True, timeout=60)


def near(actual, expected):
    assert actual is not None and math.isclose(actual, expected, rel_tol=2e-6, abs_tol=2e-6), (actual, expected)


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Supply the executable to test.')
    exe = Path(sys.argv[1]).resolve(strict=True)
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='ndc5-', dir=build) as temp:
        path = Path(temp) / 'synthetic.ndax'
        bad = Path(temp) / 'bad-range.ndax'
        fixture(path)
        fixture(bad, bad_range=True)
        options = {'formation': 0, 'cycles': [3, 2, 1]}
        result = run(exe, path, options)
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        value = json.loads(result.stdout)
        assert value['params']['mass'] == 10
        assert value['params']['profileRanges'] == [[1, 2]]
        assert value['params']['cycles'] == [1, 2]
        assert value['params']['omitted'] == [3]
        rows = value['tables'][0]['rows']
        assert len(rows) == 3
        for row, charge, discharge in zip(rows, (1.2, 1.2, None), (.96, 1.08, 1.2)):
            if charge is None:
                assert row[2] is None and row[5] is None
            else:
                near(row[2], charge)
                near(row[5], 100 * discharge / charge)
            near(row[3], discharge)
            near(row[4], discharge * 100)
            near(row[6], 1)
        assert len(value['plots']) == 2
        series = value['plots'][1]['series']
        assert len(series) == 4
        for curve, endpoint in zip(series, (120, 96, 120, 108)):
            assert len(curve['x']) == len(curve['y']) == 13
            near(curve['x'][0], 0)
            near(curve['x'][-1], endpoint)
        for curve, endpoints in zip(series, ((3.1, 4.1), (4, 3), (3.1, 4.1), (4, 3))):
            near(curve['y'][0], endpoints[0])
            near(curve['y'][-1], endpoints[1])
        rejected = run(exe, bad, options)
        assert rejected.returncode != 0, 'Invalid current range was accepted'
    print('Synthetic single-record NDC 5 full-cell analysis passed.')


if __name__ == '__main__':
    main()
