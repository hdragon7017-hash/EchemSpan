"""Compare native official-cycle-summary import against the independent Python reader.

Usage: .venv/Scripts/python.exe validation/check_summary_native.py EXE
All fixtures are temporary and no user data is modified.
"""
import csv
import json
import math
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cycling_native
cycling_native.bind = lambda *args, **kwargs: None
from long_cycle_ce import _read_table, formal_cycles, CEError
from openpyxl import Workbook
from long_cycle_ce_ranges import _sustained_onset, suggest_points

EXE = str(Path(sys.argv[1]).resolve())

def run(path, options):
    return subprocess.run([EXE, '--analyze', 'long_ce', str(path), json.dumps(options)],
                          capture_output=True, timeout=90)

def rejected(path, options):
    p = run(path, options)
    assert p.returncode != 0 and p.stderr.strip(), (path, p.stdout, p.stderr)

def compare(path, activation):
    reference = formal_cycles(_read_table(path), activation)
    p = run(path, {'activation': activation})
    assert p.returncode == 0, (path, p.stderr.decode(errors='replace'))
    result = json.loads(p.stdout)
    rows = result['tables'][0]['rows']
    assert len(rows) == len(reference), (path, rows, reference)
    for row, (number, cycle) in zip(rows, reference, strict=True):
        assert row[:4] == [number, cycle.instrument_cycle, None, None], (path, row, cycle)
        for actual, expected in zip(row[4:7], (cycle.deposition_mah, cycle.stripping_mah, cycle.ce_percent), strict=True):
            if expected is None:
                assert actual is None, (path, row, cycle)
            else:
                assert actual is not None and math.isclose(actual, expected, rel_tol=1e-14, abs_tol=1e-12), (path, row, cycle)
        assert row[7] == cycle.issue, (path, row, cycle.issue)
    series = result['plots'][0]['series'][0]
    assert series['x'] == [n for n, c in reference if c.ce_percent is not None]
    assert len(series['y']) == len(series['x'])
    values = [c.ce_percent for n,c in reference if c.ce_percent is not None]
    assert all(math.isclose(a, b, rel_tol=1e-14, abs_tol=1e-12) for a,b in zip(series['y'],values,strict=True))
    points = list(zip(series['x'],values))
    expected_onset = _sustained_onset(points)
    assert result['metrics'][3][1] == expected_onset, (path, result['metrics'][3], expected_onset)
    if path.name.startswith('range-'):
        code = "const c=require('./prototype/ui/comparison.js');const p=JSON.parse(require('fs').readFileSync(0,'utf8'));console.log(JSON.stringify([false,true].map(b=>c.range(p.points,p.onset,b))))"
        actual=json.loads(subprocess.check_output(['node','-e',code],cwd=ROOT,
                        input=json.dumps(dict(points=points,onset=expected_onset)).encode()))
        for best, got in zip((False,True),actual):
            want=suggest_points(points,best=best)
            assert got['cutoff']==want.cutoff and got['onset']==want.onset,(path,want,got)

    assert result['params']['activation'] == activation
    rejected(path, {})
    rejected(path, {'activation': 100})
    print('PASS', path.name, 'activation', activation)

with tempfile.TemporaryDirectory(prefix='echem-summary-') as tmp:
    root = Path(tmp)
    for name,values in [('gradual',[99.5]*32+[97,95,93,90,88,60,57,50,48,46,30]),
                        ('zero',[98.5]*26+[87,0,0,0,0]),('stable',[99.]*32),
                        ('gap',[99.]*26+[95,80,70,53,50,None,49,40])]:
        path=root/('range-'+name+'.csv')
        with path.open('w',encoding='utf8',newline='') as f:
            w=csv.writer(f);w.writerow(['Cycle','CE (%)'])
            w.writerows(enumerate(values,1))
        compare(path,0)
    table = [
        ['说明', '仪器导出'],
        ['循环序号', '放电容量(mAh)', '充电容量(mAh)', '库仑效率(%)'],
        [10, 1.23456789012345, 1.2, 98],
        [11, 0, 0.1, 99],
        [13, 2, 2.01, 100.5],
        [14, '', 1, '98.25%'],
        [15, '', '', ''],
        [16, 1, -1, 99],
        [17, 1, 0.5, 50],
    ]
    for encoding in ('utf-8-sig', 'gb18030', 'utf-16'):
        path = root / (encoding + '.csv')
        with path.open('w', encoding=encoding, newline='') as f:
            csv.writer(f).writerows(table)
        compare(path, 0)
        compare(path, 1)
    path = root / 'units.csv'
    with path.open('w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows([['Cycle Number','Discharge Capacity (Ah)','Charge Capacity (uAh)','CE (%)'],
                                 [5,'0.00123456789012345','1200','97.2'], [7,'0.002','1900','95']])
    compare(path, 0)
    path = root / 'efficiency.csv'
    with path.open('w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows([['cycle','CE (%)'], [3,'98.1234567890123%'], [4,'--'], [5,101], [6,-1], [9,99]])
    compare(path, 1)
    path = root / 'malformed-percent.csv'
    path.write_text('Cycle,CE (%)\n1,98%%\n2,99\n', encoding='utf-8')
    compare(path, 0)
    path = root / 'duplicate-ids.csv'
    path.write_text('Cycle,CE (%)\n2,98\n2,99\n5,100\n', encoding='utf-8')
    compare(path, 0)
    path = root / 'overflow.csv'
    path.write_text('Cycle,Discharge Capacity (mAh),Charge Capacity (mAh)\n1,1e308,1e308\n', encoding='utf-8')
    rejected(path, {'activation': 0})
    path = root / 'summary.xlsx'
    book = Workbook(); sheet = book.active; sheet.title = '循环汇总'
    for row in table: sheet.append(row)
    book.create_sheet('说明').append(['其他'])
    book.save(path)
    compare(path, 0)
    path = root / 'percent.xlsx'
    book = Workbook(); sheet = book.active
    sheet.append(['Cycle', 'CE (%)']); sheet.append([1, .987654321]); sheet['B2'].number_format = '0.0000%'
    sheet.append([2, .99]); sheet['B3'].number_format = '0.00%'
    book.save(path); compare(path, 0)
    # Literal/escaped percent signs do not scale numeric values. This also
    # compares the format interpretation with openpyxl's independent reader.
    path = root / 'literal-percent.xlsx'
    book = Workbook(); sheet = book.active
    sheet.append(['Cycle', 'CE (%)']); sheet.append([1, 98.75]); sheet['B2'].number_format = '0.00"%"'
    sheet.append([2, 99]); book.save(path); compare(path, 0)

    def rewritten(name, changes):
        output = root / name
        with zipfile.ZipFile(root / 'percent.xlsx') as src, zipfile.ZipFile(output, 'w') as dst:
            for item in src.infolist():
                if item.filename in changes:
                    data = changes[item.filename]
                    if data is None:
                        continue
                    if callable(data):
                        data = data(src.read(item.filename))
                else:
                    data = src.read(item.filename)
                dst.writestr(item, data)
            for key, value in changes.items():
                if key not in src.namelist() and value is not None:
                    dst.writestr(key, value)
        return output

    def alter_sheet(old, new):
        def alter(data):
            assert old in data, (old, data)
            return data.replace(old, new, 1)
        return alter

    invalid = [
        rewritten('bad-styles-xml.xlsx', {'xl/styles.xml': b'<styleSheet><broken>'}),
        rewritten('bad-styles-root.xlsx', {'xl/styles.xml': b'<wrong/>'}),
        rewritten('missing-styles.xlsx', {'xl/styles.xml': None}),
        rewritten('bad-style-index.xlsx', {'xl/worksheets/sheet1.xml': alter_sheet(b's="1"', b's="99999"')}),
        rewritten('noninteger-style-index.xlsx', {'xl/worksheets/sheet1.xml': alter_sheet(b's="1"', b's="oops"')}),
        rewritten('bad-format-id.xlsx', {'xl/styles.xml': alter_sheet(b'numFmtId="164"', b'numFmtId="oops"')}),
        rewritten('missing-format.xlsx', {'xl/styles.xml': alter_sheet(b'numFmtId="164"', b'numFmtId="888"')}),
        rewritten('bad-shared-xml.xlsx', {'xl/sharedStrings.xml': b'<sst><broken>'}),
        rewritten('bad-shared-ref.xlsx', {'xl/worksheets/sheet1.xml': alter_sheet(b'<c r="B2" s="1" t="n"><v>0.9876543209999999</v></c>', b'<c r="B2" t="s"><v>99</v></c>')}),
    ]
    # Corrupt the stored bytes while keeping ZIP metadata/CRC unchanged.
    crc_file = rewritten('bad-styles-crc.xlsx', {})
    with zipfile.ZipFile(crc_file) as z:
        info = z.getinfo('xl/styles.xml')
        offset = info.header_offset
    raw = bytearray(crc_file.read_bytes())
    name_len, extra_len = struct.unpack_from('<HH', raw, offset + 26)
    data_offset = offset + 30 + name_len + extra_len
    raw[data_offset + info.compress_size // 2] ^= 1
    crc_file.write_bytes(raw)
    invalid.append(crc_file)
    for bad in invalid:
        rejected(bad, {'activation': 0})
        print('REJECTED', bad.name)
    # A cached string formula remains a string even with a percent style.
    text_cache = rewritten('formula-text-cache.xlsx', {'xl/worksheets/sheet1.xml': alter_sheet(
        b'<c r="B2" s="1" t="n"><v>0.9876543209999999</v></c>',
        b'<c r="B2" s="1" t="str"><f>"0.99"</f><v>0.99</v></c>')})
    compare(text_cache, 0)

    path = root / 'date-style.xlsx'
    book = Workbook(); sheet = book.active
    sheet.append(['Cycle', 'CE (%)']); sheet.append([1, 99]); sheet['B2'].number_format = 'hh:mm:ss'
    sheet.append([2, 98]); book.save(path); compare(path, 0)
    path = root / 'date-cycle.xlsx'
    book = Workbook(); sheet = book.active
    sheet.append(['Cycle', 'CE (%)']); sheet.append([1, 99]); sheet['A2'].number_format = 'mm-dd-yy'
    book.save(path); rejected(path, {'activation': 0})
    for value, datatype in [('#N/A', 'e'), (False, 'b')]:
        path = root / ('nonempty-' + datatype + '.xlsx')
        book = Workbook(); sheet = book.active
        sheet.append(['Cycle', 'CE (%)']); sheet.append([1, 99]); sheet['B4'] = value
        sheet['B4'].data_type = datatype; book.save(path)
        try:
            _read_table(path)
            raise AssertionError('Python accepted a nonempty row without a cycle number')
        except CEError:
            pass
        rejected(path, {'activation': 0})
    for number in (100, 101):
        path = root / f'header-row-{number}.xlsx'
        book = Workbook(); sheet = book.active
        sheet.cell(number, 1, 'Cycle'); sheet.cell(number, 2, 'CE (%)')
        sheet.cell(number + 1, 1, 1); sheet.cell(number + 1, 2, 99)
        book.save(path)
        if number == 100:
            compare(path, 0)
        else:
            try:
                _read_table(path)
                raise AssertionError('Python accepted a header beyond row 100')
            except CEError:
                pass
            rejected(path, {'activation': 0})
    # openpyxl does not cache formulas; no-cache cells must remain missing.
    path = root / 'formula.xlsx'
    book = Workbook(); sheet = book.active; sheet.append(['Cycle', 'CE (%)'])
    sheet.append([1, '=1+1']); sheet.append([2, 98.7]); book.save(path); compare(path, 0)
    path = root / 'ambiguous.xlsx'
    book = Workbook(); book.active.append(['cycle', 'CE (%)']); book.active.append([1, 99])
    sheet = book.create_sheet('another'); sheet.append(['cycle', 'CE (%)']); sheet.append([1, 98]); book.save(path)
    rejected(path, {'activation': 0})
    path = root / 'invalid.csv'; path.write_text('Cycle,CE (%)\nabc,99\n', encoding='utf-8'); rejected(path, {'activation': 0})
    path = root / 'duplicate.csv'; path.write_text('Cycle,CE (%),CE (%)\n1,99,99\n', encoding='utf-8'); rejected(path, {'activation': 0})
    path = root / 'truncated.xlsx'; path.write_bytes(b'PK\x03\x04bad'); rejected(path, {'activation': 0})
    path = root / 'density.csv'; path.write_text('Cycle,Discharge Capacity (mAh/g),Charge Capacity (mAh/g)\n1,1,1\n', encoding='utf-8'); rejected(path, {'activation': 0})
print('All synthetic summary checks passed.')

