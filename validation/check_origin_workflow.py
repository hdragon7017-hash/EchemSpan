"""Exercise UI -> Rust -> editable Origin project with local experiment files.

Run serially: python validation/check_origin_workflow.py EXE AURBACH HALF
    SYMMETRIC FULL RATE [--routes long_ce cycle_profiles ...] [--build-only]
The executable must include the current native --analyze and --publication-origin.
"""
import argparse
import shutil
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ROUTES = ('aurbach', 'long_ce', 'cycle_profiles', 'symmetric_cycle',
          'symmetric_rate', 'full_cycling', 'full_rate')
AUDIT = {'aurbach': 'Steps', 'long_ce': 'Cycles', 'cycle_profiles': 'BranchData',
         'symmetric_cycle': 'Audit', 'symmetric_rate': 'Audit',
         'full_cycling': 'CycleAudit', 'full_rate': 'CycleAudit'}


def tables(sample):
    """Mirror title replacement and ordering in publication_origin.rs."""
    result = list(sample['data'].get('tables', []))
    for extra in sample.get('audit', []):
        index = next((i for i, t in enumerate(result) if t['title'] == extra['title']), None)
        if index is None:
            result.append(extra)
        else:
            result[index] = extra
    if 'metrics' in sample['data']:
        result.append({'title': 'Metrics', 'rows': sample['data']['metrics']})
    if not sample.get('audit'):
        for i, plot in enumerate(sample['data'].get('plots', [])):
            for j, _ in enumerate(plot['series']):
                result.append({'title': f'Source plot {i+1} series {j+1}'})
    result.append({'title': 'Sample information'})
    return result


def sheet_name(title, index):
    name = re.sub('[^A-Za-z0-9_]', '', title)
    if not name or name[0].isdigit():
        name = f'Table{index}'
    return name[:20]


def cell_equal(actual, expected):
    if expected is None:
        return actual is None or actual == '' or isinstance(actual, (float, np.floating)) and math.isnan(actual)
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return isinstance(actual, (int, float, np.number)) and float(actual) == float(expected)
    return str(actual) == str(expected)


def check_numeric_cells(sheet, table):
    # Read each column once. A single spot check can miss a decimal rounded
    # by JSON conversion or a value displaced by an adjacent text/blank cell.
    count = 0
    for col_index in range(len(table['headers'])):
        column = sheet.to_list(col_index)
        for row_index, row in enumerate(table['rows']):
            value = row[col_index]
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                actual = column[row_index] if row_index < len(column) else '<missing row>'
                assert row_index < len(column) and cell_equal(actual, value), (
                    table['title'], row_index, col_index, 'expected', value, 'actual', actual)
                count += 1
    assert count, f"No numeric value in audit table {table['title']}"
    return count


def verify(exe, files, selected, build_only=False, classic_layout=False, review=None):
    if not build_only:
        import originpro as op
        from origin_output import origin_session
        from check_origin_style import assert_style, graph_geometry, reference_geometry
    with TemporaryDirectory(dir=ROOT / 'build', prefix='check-origin-workflow-') as td:
        temp = Path(td)
        for route in selected:
            payload_path = temp / 'payload.json'
            generated = subprocess.run(['node', str(ROOT / 'validation/native_book_payload.cjs'),
                                        str(exe), route, str(files[route]), str(payload_path),
                                        'classic' if classic_layout else 'standard', 'synthetic' if review else ''],
                                       capture_output=True, timeout=300)
            assert generated.returncode == 0, generated.stderr.decode('utf-8', errors='replace')
            payload = json.loads(payload_path.read_text(encoding='utf-8'))
            assert payload['route'] == route and payload['plots']
            assert payload['classicLayout'] is classic_layout
            if route == 'aurbach' and classic_layout:
                assert payload['samples'][0]['options']['area'] == 1.13
            if route == 'long_ce':
                assert len(payload['samples']) == 2 and len(payload['plots']) == 2
            for sample in payload['samples']:
                assert any(t['title'] == AUDIT[route] for t in sample.get('audit', [])), (
                    route, 'missing rich audit', [t['title'] for t in sample.get('audit', [])])
            if build_only:
                print('built', route, generated.stdout.decode('utf-8').strip(), flush=True)
                continue
            target = temp / (route + '.opju')
            with payload_path.open('rb') as source:
                result = subprocess.run([str(exe), '--publication-origin', str(target)], stdin=source,
                                        capture_output=True, timeout=600)
            assert result.returncode == 0, result.stderr.decode('utf-8', errors='replace')
            with Image.open(target.with_suffix('.png')) as image:
                image.load()
                assert image.width == 2400 and image.height > 0
                preview_size = image.size
            if review:
                review.mkdir(parents=True, exist_ok=True)
                for suffix in ('.opju', '.png'):
                    shutil.copyfile(target.with_suffix(suffix), review / (route + suffix))
            with origin_session(op, RuntimeError):
                defaults = [reference_geometry(op, route, plot) for plot in payload['plots']]
                assert op.open(str(target), readonly=True)
                for i, plot in enumerate(payload['plots']):
                    graph = op.find_graph(f'ESGraph{i}')
                    assert graph and sum(len(graph[n].plot_list()) for n in range(len(graph))) == sum(
                        bool(line['x']) for line in plot['series'])
                    sheet = op.find_sheet('w', f'[ESData{i}]1')
                    assert sheet
                    assert graph.lname and not graph.lname.startswith('ESGraph'), (route, i, graph.lname)
                    assert sheet.get_book().lname == graph.lname + ' - data', (route, i, sheet.get_book().lname)
                    geometry = graph_geometry(op, graph)
                    assert geometry == defaults[i], (route, i, geometry, defaults[i])
                    if i == 0:
                        width, height = geometry[0][:2]
                        assert abs(preview_size[1] - preview_size[0] * height / width) <= 1, (route, preview_size)
                    assert_style(op, graph, plot, route)
                    if classic_layout and route.startswith('full_'):
                        details = plot['fullCell']
                        assert '1.31' in details['condition']
                        label = graph[0].label('Text')
                        assert label and '1.31' in label.text, (route, i, 'loading')
                        if i == 0:
                            legend = graph[0].label('Legend')
                            assert legend and details['name'] in legend.text, (route, 'sample key')
                            if route == 'full_cycling' and len(graph) > 1:
                                extra = graph[1].label('Legend')
                                assert not extra or not extra.text, 'CE key covers loading conditions'
                        if i == 1:
                            sample = graph[0].label('Text1')
                            assert sample and details['name'] in sample.text, (route, i, 'sample')
                        if route == 'full_rate' and i == 0:
                            assert details['markers'], 'missing rate stages'
                            for n, marker in enumerate(details['markers'], 1):
                                current = graph[0].label(f'ESRate{n}')
                                assert current and float(current.text) == float(marker['text']), (route, n, marker)
                    if route == 'aurbach' and plot.get('aurbachAnnotations'):
                        for label in ('AurbachCurrent', 'AurbachReservoir', 'AurbachCycling'):
                            assert graph[0].label(label) and graph[0].label(label).text, (route, label)
                    for j, line in enumerate(plot['series']):
                        for offset, key in enumerate(('x', 'y')):
                            np.testing.assert_array_equal(sheet.to_list(2*j+offset)[:len(line[key])],
                                                          np.array(line[key], dtype=float))
                index = numeric = 0
                for sample in payload['samples']:
                    book_index = index
                    used = set()
                    for table in tables(sample):
                        name = sheet_name(table['title'], index)
                        if classic_layout:
                            base, suffix = name, 1
                            while name.lower() in used:
                                tail = f'_{suffix}'
                                name = base[:20-len(tail)] + tail
                                suffix += 1
                            used.add(name.lower())
                        book = book_index if classic_layout else index
                        sheet = op.find_sheet('w', f'[ESAudit{book}]{name}')
                        assert sheet, (route, book, name)
                        label = sample['name'] + ' / ' + ('Audit' if classic_layout else table['title'])
                        assert sheet.get_book().lname == label[:80], (route, index, sheet.get_book().lname)
                        if table['title'] == AUDIT[route]:
                            numeric += check_numeric_cells(sheet, table)
                        if route == 'cycle_profiles' and table['title'] == 'Metadata':
                            values = sheet.to_list(1)
                            checked = set()
                            for row_index, row in enumerate(table['rows']):
                                value = row[1]
                                if value is not None:
                                    assert row_index < len(values) and cell_equal(values[row_index], value), (row_index, value)
                                    checked.add('number' if isinstance(value, (float, int)) else 'text')
                            assert checked == {'number', 'text'}
                        index += 1
            print('verified', route, len(payload['samples']), 'samples', len(payload['plots']), 'editable graphs', numeric, 'audit numbers', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('exe', 'aurbach', 'half', 'symmetric', 'full', 'rate'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--routes', nargs='+', choices=ROUTES, default=ROUTES)
    parser.add_argument('--build-only', action='store_true')
    parser.add_argument('--classic-layout', action='store_true')
    parser.add_argument('--single-process', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    file_map = {'aurbach': args.aurbach, 'long_ce': args.half, 'cycle_profiles': args.half,
                'symmetric_cycle': args.symmetric, 'symmetric_rate': args.symmetric,
                'full_cycling': args.full, 'full_rate': args.rate}
    if not args.build_only and not args.single_process:
        # originpro's process-global COM connection cannot be reused after exit.
        for route in args.routes:
            command = [sys.executable, str(Path(__file__).resolve()), str(args.exe),
                       str(args.aurbach), str(args.half), str(args.symmetric), str(args.full), str(args.rate),
                       '--single-process', '--routes', route]
            if args.classic_layout:
                command.append('--classic-layout')
            subprocess.run(command, check=True)
    else:
        verify(args.exe.resolve(), {k: v.resolve() for k, v in file_map.items()}, args.routes, args.build_only, args.classic_layout)
