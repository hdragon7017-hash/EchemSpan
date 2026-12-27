"""Verify MCP synthetic exports with Origin. Run serially with no other Origin session.

Usage: python validation/check_mcp_origin.py EXE [--routes ROUTE ...]
Requires Node, Origin, originpro, numpy and Pillow. Each run retains its fixtures,
OPJU/PNG files and diagnostics under build/mcp-origin-check-* for review.
"""
import argparse
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'validation'))
from check_origin_style import ROUTES, assert_data, assert_style, graph_geometry, reference_geometry
from check_origin_workflow import AUDIT, check_numeric_cells, sheet_name, tables
from check_tafel_origin_native import check_book
from origin_output import origin_session
from synthetic_cells import generate, _write

OPTIONS = {
    'tafel': {'area': 1.13}, 'aurbach': {}, 'long_ce': {'activation': 0},
    'cycle_profiles': {'diameter': 12, 'cycles': [1, 2, 3]},
    'symmetric_cycle': {}, 'symmetric_rate': {},
    'full_cycling': {'mass': 10, 'formation': 0},
    'full_rate': {'mass': 10, 'formation': 0},
}


class Client:
    def __init__(self, exe, env, diagnostic):
        self.log = diagnostic.open('wb')
        self.proc = subprocess.Popen([str(exe), '--mcp'], cwd=ROOT, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.log, bufsize=0)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.serial = 0

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def send(self, method, params, notify=False):
        self.serial += 1
        message = {'jsonrpc': '2.0', 'method': method, 'params': params}
        if not notify:
            message['id'] = self.serial
        self.proc.stdin.write((json.dumps(message, ensure_ascii=False) + '\n').encode('utf8'))
        self.proc.stdin.flush()
        if notify:
            return None
        try:
            line = self.lines.get(timeout=1800)
        except queue.Empty as exc:
            raise TimeoutError(f'MCP timed out: {method}') from exc
        if line is None:
            raise RuntimeError(f'MCP closed stdout while waiting for {method}; see diagnostic log')
        response = json.loads(line.decode('utf8'))
        assert response.get('jsonrpc') == '2.0' and response.get('id') == self.serial, response
        assert 'error' not in response, response
        return response['result']

    def close(self):
        try:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=20)
        finally:
            self.proc.stdout.close()
            self.log.close()


def analyze(exe, route, source, options):
    result = subprocess.run([str(exe), '--analyze', route, str(source),
                             json.dumps(options, ensure_ascii=False)],
                            cwd=ROOT, capture_output=True, timeout=300, check=True)
    return json.loads(result.stdout)


def expected_book(exe, route, sources, options, analyses):
    """Use the actual UI book builder with independently acquired native analysis."""
    items = []
    for source, data in zip(sources, analyses, strict=True):
        data['revision'] = 'test-revision'
        audit = None
        if route != 'tafel':
            audit = analyze(exe, route, source, {**options, '_audit': True})
            audit['revision'] = data['revision']
            assert [m[1] for m in audit['metrics']] == [m[1] for m in data['metrics']]
        items.append({'path': str(source), 'options': options, 'data': data, 'audit': audit,
                      'name': f'S{len(items)+1:02d}' if len(sources) > 1 else None})
    js = r"""
const fs=require('fs');
require('./prototype/ui/comparison.js');require('./prototype/ui/advanced.js');
require('./prototype/ui/publication.js');require('./prototype/ui/books.js');
const {build}=require('./prototype/ui/mcp-render.js');
build(JSON.parse(fs.readFileSync(0,'utf8'))).then(x=>process.stdout.write(JSON.stringify(x)))
.catch(e=>{console.error(e.stack||String(e));process.exitCode=1;});
"""
    result = subprocess.run(['node', '-e', js], cwd=ROOT,
                            input=json.dumps({'route': route, 'items': items}, ensure_ascii=False).encode('utf8'),
                            capture_output=True, timeout=300, check=True)
    return json.loads(result.stdout)


def check_metrics(actual, expected):
    assert isinstance(actual, list) and len(actual) == len(expected), (actual, expected)
    # Labels may be localized; check values and units rather than translated names.
    for got, want in zip(actual, expected, strict=True):
        assert len(got) >= 3 and len(want) >= 3, (got, want)
        if isinstance(want[1], (float, int)) and not isinstance(want[1], bool):
            np.testing.assert_allclose(got[1], want[1], rtol=1e-12, atol=0)
        else:
            assert got[1] == want[1], (got, want)
        assert got[2] == want[2], (got, want)


def result_export(client, name, arguments, route, analyses, output_dir):
    result = client.send('tools/call', {'name': name, 'arguments': arguments})
    assert not result.get('isError'), result
    content = result.get('structuredContent')
    assert isinstance(content, dict) and content.get('status') == 'ok', result
    items, outputs = content['items'], content['outputs']
    assert len(items) == len(analyses) and len(outputs) == 1, content
    for item, data in zip(items, analyses, strict=True):
        check_metrics(item['metrics'], data['metrics'])
    output = outputs[0]
    assert output['route'] == route and output['samples'] == len(analyses), output
    assert output['itemNumbers'] == list(range(1, len(analyses)+1))
    if len(items) > 1:
        assert [item['sample'] for item in items] == ['S01', 'S02']
    opju, png = Path(output['opju']), Path(output['png'])
    assert opju.is_absolute() and png.is_absolute() and opju.parent == output_dir and png.parent == output_dir
    assert opju.suffix.lower() == '.opju' and png == opju.with_suffix('.png')
    assert opju.is_file() and opju.stat().st_size > 1024 and png.is_file()
    with Image.open(png) as image:
        image.load()
        assert image.width == (2800 if route == 'tafel' else 2400) and image.height > 0
    return opju


def check_project(op, route, path, expected):
    if route == 'tafel':
        check_book(op, path, expected)
        return
    defaults = [reference_geometry(op, route, plot) for plot in expected['plots']]
    assert op.open(str(path), readonly=True), path
    for index, plot in enumerate(expected['plots']):
        graph = op.find_graph(f'ESGraph{index}')
        sheet = op.find_sheet('w', f'[ESData{index}]1')
        assert graph and sheet, (route, index, 'missing editable graph or worksheet')
        assert graph.lname and sheet.get_book().lname == graph.lname + ' - data'
        geometry = graph_geometry(op, graph)
        assert geometry == defaults[index], (route, index, geometry, defaults[index])
        assert_data(graph, sheet, plot, route)
        assert_style(op, graph, plot, route)
    assert not op.find_graph(f"ESGraph{len(expected['plots'])}"), (route, 'unexpected graph')
    index = numeric = 0
    for sample in expected['samples']:
        for table in tables(sample):
            name = sheet_name(table['title'], index)
            sheet = op.find_sheet('w', f'[ESAudit{index}]{name}')
            assert sheet, (route, index, name)
            if table['title'] == AUDIT[route]:
                numeric += check_numeric_cells(sheet, table)
            index += 1
    assert numeric > 0, (route, 'missing audit values')
    print(f"verified {route}: {len(expected['samples'])} samples, {len(expected['plots'])} editable graphs, {numeric} audit values", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('--routes', nargs='+', choices=ROUTES, default=ROUTES)
    parser.add_argument('--direct-paths', action='store_true', help='Test per-source destinations with no pre-authorized roots')
    parser.add_argument('--folder-only', action='store_true', help='Run just the path-only batch and collision test')
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    (ROOT / 'build').mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix='mcp-origin-check-', dir=ROOT / 'build')).resolve()
    source_dir, output_dir = run / 'fixtures', run / 'outputs'
    source_dir.mkdir()
    output_dir.mkdir()
    generated = generate(source_dir / 'cells')
    tafel = source_dir / 'synthetic-tafel.txt'
    shutil.copyfile(ROOT / 'validation/batch-fixtures/group-a/sample.txt', tafel)
    if args.direct_paths:
        tafel.write_bytes(b'Electrode Area (cm2) = 1.13\n' + tafel.read_bytes())
    batch = source_dir / '对称电池'
    batch.mkdir()
    sources = [batch / 'A.ndax', batch / 'B.ndax']
    protocol = [(2, 2, 3600, None, None, None), (3, 1, 3600, 1.0, None, None), (4, 5, 0, None, 2, 3)]
    for i, sample in enumerate(sources):
        records = []
        for cycle in range(1, 4):
            records.extend([(2, 2, cycle, 3600, 1., 0.2, -0.1),
                            (3, 1, cycle, 3600, 0.9, 0.04+i*0.02, 0.06+i*0.02)])
        _write(sample, protocol, records)
    mapping = {'tafel': tafel, 'aurbach': generated['ace'], 'long_ce': generated['half'],
               'cycle_profiles': generated['half'], 'symmetric_cycle': generated['symmetric'],
               'symmetric_rate': generated['symmetric'], 'full_cycling': generated['full_cycling'],
               'full_rate': generated['full_rate']}
    print('Review artifacts:', run, flush=True)
    exports = []
    with tempfile.TemporaryDirectory(prefix='mcp-localappdata-', dir=ROOT / 'build') as td:
        config_dir = Path(td) / 'EchemSpan'
        config_dir.mkdir()
        config = {'enabled': True, 'roots': [str(source_dir)], 'output': str(output_dir), 'presets': {}}
        if args.direct_paths:
            config.update(direct_paths=True, roots=[], output=None)
        (config_dir / 'mcp-v1.json').write_text(json.dumps(config, ensure_ascii=False), encoding='utf8')
        env = os.environ.copy()
        env['LOCALAPPDATA'] = str(Path(td).resolve())
        client = Client(exe, env, run / 'mcp-stderr.log')
        try:
            init = client.send('initialize', {'protocolVersion': '2025-11-25',
                'capabilities': {}, 'clientInfo': {'name': 'echemspan-origin-validation', 'version': '1'}})
            assert init.get('protocolVersion') == '2025-11-25', init
            client.send('notifications/initialized', {}, notify=True)
            for route in ([] if args.folder_only else dict.fromkeys(args.routes)):
                source, options = mapping[route], OPTIONS[route]
                analyses = [analyze(exe, route, source, options)]
                arguments = {'path': str(source), 'method': route, 'options': options}
                if args.direct_paths and route == 'tafel':
                    arguments = {'path': str(source)}
                dest = source.parent / 'EchemSpan导出' if args.direct_paths else output_dir
                path = result_export(client, 'export_origin', arguments, route, analyses, dest)
                expected = expected_book(exe, route, [source], options, analyses)
                exports.append((route, path, expected))
                print('exported', route, path.name, flush=True)
            # Always exercise the separate multi-sample batch path, including when
            # --routes is used to narrow the individual export checks.
            route, options = 'symmetric_cycle', OPTIONS['symmetric_cycle']
            if args.direct_paths:
                output_dir = batch / 'EchemSpan导出'
                output_dir.mkdir()
            occupied = [output_dir / 'EchemSpan_symmetric_cycle_2-samples.opju',
                        output_dir / 'EchemSpan_symmetric_cycle_2-samples-2.png']
            for file in occupied:
                file.write_bytes(b'synthetic collision sentinel')
            analyses = [analyze(exe, route, p, options) for p in sources]
            path = result_export(client, 'process_batch', {'path': str(batch)}, route, analyses, output_dir)
            assert path.name == 'EchemSpan_symmetric_cycle_2-samples-3.opju', path
            for file in occupied:
                assert file.read_bytes() == b'synthetic collision sentinel'
                file.unlink()
            print('verified path-only export and both name collisions', flush=True)
            expected = expected_book(exe, route, sources, options, analyses)
            assert len(expected['samples']) == 2 and len(expected['plots'][0]['series']) == 2
            exports.append((route, path, expected))
            if args.direct_paths:
                nested = batch / '分组'
                nested.mkdir()
                third = nested / sources[0].name
                shutil.copyfile(sources[0], third)
                result = client.send('tools/call', {'name': 'process_batch', 'arguments': {'path': str(batch)}})
                report = result['structuredContent']
                assert report['status'] == 'ok' and len(report['outputs']) == 2, report
                assert [o['itemNumbers'] for o in report['outputs']] == [[1,2],[3]]
                for o, sample_files in zip(report['outputs'], (sources, [third]), strict=True):
                    saved = Path(o['opju'])
                    assert saved.parent == sample_files[0].parent / 'EchemSpan导出'
                    assert Path(o['png']) == saved.with_suffix('.png') and saved.is_file()
                    with Image.open(o['png']) as image:
                        image.load()
                        assert image.width == 2400
                    data = [analyze(exe, route, p, options) for p in sample_files]
                    exports.append((route, saved, expected_book(exe, route, sample_files, options, data)))
                assert not list((run/'outputs').iterdir())
                print('verified recursive grouping by source directory with duplicate basenames', flush=True)
        finally:
            client.close()
    # originpro cannot reconnect after exit in a process; use one serial session
    # after all export subprocesses have exited, preserving any user session.
    import originpro as op
    with origin_session(op, RuntimeError):
        for route, path, expected in exports:
            check_project(op, route, path, expected)
    print('All requested MCP Origin checks passed. Artifacts:', run, flush=True)


if __name__ == '__main__':
    main()
