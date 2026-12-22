"""Exercise --publication-origin with real native analysis results.

Usage: python validation/check_publication_book.py EXE AURBACH_NDAX HALF_CELL
Runs Origin COM serially; execute only when no other Origin test is running.
"""
import json
import copy
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from origin_output import origin_session


def scene(plot, route, index):
    result = dict(plot)
    result['series'] = [line for line in plot['series'] if any(
        x is not None and y is not None for x, y in zip(line['x'], line['y']))]
    if not result['series']:
        return None

    def limits(values):
        lo, hi = min(values), max(values)
        margin = (hi - lo or 1) * .05
        return [lo-margin, hi+margin]

    lines = result['series']
    bounds = limits([v for line in lines for v in line['x'] if v is not None])
    bounds += limits([v for line in lines if line.get('axis', 0) == 0
                      for v in line['y'] if v is not None])
    right = [v for line in lines if line.get('axis', 0) == 1
             for v in line['y'] if v is not None]
    if right:
        result['rightLimits'] = limits(right)
    result.update(limits=bounds, route=route, plotIndex=index, publication=True,
                  serif=True, textSize=19, grid=False)
    return result


def verify(exe, ace, half):
    import originpro as op
    with TemporaryDirectory(dir=ROOT / 'build') as temp:
        for route, source in [('aurbach', ace), ('long_ce', half), ('cycle_profiles', half)]:
            options = {'from': 1, 'to': 3} if route == 'cycle_profiles' else {}
            raw = subprocess.run([str(exe), '--analyze', route, str(source), json.dumps(options)],
                                 capture_output=True, check=True, timeout=60)
            data = json.loads(raw.stdout)
            plots = [s for i, p in enumerate(data['plots']) if (s := scene(p, route, i))]
            if route == 'long_ce':
                full = copy.deepcopy(plots[0])
                for line in plots[0]['series']:
                    end = max(1, len(line['x']) // 2)
                    line['x'], line['y'] = line['x'][:end], line['y'][:end]
                plots.append(full)
            if route == 'aurbach':
                plots[0]['ce'] = data['metrics'][0][1]
            payload = {'route': route, 'en': True, 'samples': [{'name': source.name,
                       'data': data, 'options': options, 'metadata': {}, 'color': '#346f70',
                       'onset': None, 'cutoff': None,
                       'audit': [{'title': 'AuditExtra', 'headers': ['Number', 'Text'],
                                  'units': ['mV', ''], 'rows': [[7.5, 'sample'], [None, 'quoted']]}]}], 'plots': plots}
            target = Path(temp) / (route + '.opju')
            result = subprocess.run([str(exe), '--publication-origin', str(target)],
                                    input=json.dumps(payload).encode(), capture_output=True, timeout=180)
            assert result.returncode == 0, result.stderr.decode(errors='replace')
            with Image.open(target.with_suffix('.png')) as image:
                image.load()
                assert image.width == 2400
            with origin_session(op, RuntimeError):
                assert op.open(str(target), readonly=True)
                for i, plot in enumerate(plots):
                    graph = op.find_graph(f'ESGraph{i}')
                    assert graph
                    sheet = op.find_sheet('w', f'[ESData{i}]1')
                    assert sheet
                    for j, line in enumerate(plot['series']):
                        for offset, key in enumerate(('x', 'y')):
                            np.testing.assert_array_equal(
                                sheet.to_list(2*j+offset)[:len(line[key])],
                                np.array(line[key], dtype=float))
                assert op.find_sheet('w', '[ESAudit0]1')
                extra = op.find_sheet('w', f"[ESAudit{len(data['tables'])}]AuditExtra")
                assert extra
                np.testing.assert_array_equal(extra.to_list(0)[:2], [7.5, np.nan])
                assert extra.to_list(1)[:2] == ['sample', 'quoted']
            # Never replace either half of an existing output pair.
            before = target.read_bytes()
            retry = subprocess.run([str(exe), '--publication-origin', str(target)],
                                   input=json.dumps(payload).encode(), capture_output=True, timeout=60)
            assert retry.returncode and target.read_bytes() == before
            print('verified', route, len(plots), 'editable graphs')


if __name__ == '__main__':
    verify(*map(Path, sys.argv[1:]))
