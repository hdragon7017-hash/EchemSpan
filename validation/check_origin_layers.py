"""Reopen native Origin output and check both axes, plot bindings, units and missing data."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from origin_output import origin_session
from plot_limits import origin_axis_range


def limits(lines, key, side=None):
    values = [v for col in lines if side is None or col.get('axis', 0) == side
              for v in col[key] if v is not None]
    lo, hi = min(values), max(values)
    delta = (hi - lo or 1.) * .05
    return [lo - delta, hi + delta]


def check(exe, cycling, tafel):
    outputs = []
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as td:
        for route, source in [('full_cycling', cycling), ('tafel', tafel), ('gaps', None)]:
            if source:
                result = subprocess.check_output([exe, '--analyze', route, source, '{}'], timeout=50)
                scene = json.loads(result)['plots'][0]
            else:
                scene = dict(xlabel='时间 (h)', ylabel='电压 (V)', rightLabel='CE (%)', series=[
                    dict(label='测试甲', x=[0., 1., 2., 3.], y=[1., None, 2., 1.],
                         color='#006299', width=2.5, marker='circle', radius=3.5),
                    dict(label='测试乙', x=[1., 2., 3.], y=[95., 96., 99.], axis=1,
                         color='#d15e30', width=0, marker='hollow', radius=3.0),
                    dict(label='测试丙', x=[0.5, 1.5, 2.5], y=[1.1, 1.2, 1.3],
                         color='#228844', width=1.5)])
            lines = scene['series']
            scene.update(limits=limits(lines, 'x') + limits(lines, 'y', 0), plotIndex=0,
                         route=route, grid=False, textSize=18, serif=True, publication=True,
                         hideLegend=route == 'gaps')
            if 'rightLabel' in scene:
                scene['rightLimits'] = limits(lines, 'y', 1)
            target = Path(td) / (route + '.opju')
            request = json.dumps(scene, ensure_ascii=False).encode()
            run = subprocess.run([exe, '--origin-direct', target], input=request,
                                 timeout=130, capture_output=True)
            assert run.returncode == 0, (route, run.stderr.decode(errors='replace'))
            with Image.open(target.with_suffix('.png')) as im:
                im.load()
                assert im.width == 2400
                im.thumbnail((780, 570))
                assert len(im.convert('RGB').getcolors(im.width * im.height)) > 12
                if os.getenv('ECHEMSPAN_QA_PREVIEW') == '1':
                    im.save(ROOT / 'build' / ('native-check-' + route + '.png'))
            outputs.append((target, scene))
            print('saved', route, target.stat().st_size, flush=True)
            # Occupied outputs must never trigger an overwrite or a second export.
            pair = [target, target.with_suffix('.png')]
            before = [p.read_bytes() for p in pair]
            assert subprocess.run([exe, '--origin-direct', target], input=request,
                                  timeout=10, capture_output=True).returncode != 0
            assert before == [p.read_bytes() for p in pair]
        import originpro as op
        with origin_session(op, RuntimeError):
            for target, scene in outputs:
                assert op.open(str(target), readonly=True)
                graph = op.find_graph('EchemSpan')
                sheet = next(b[0] for b in op.pages('w') if b.lname == 'EchemSpan Data')
                assert len(graph) == 1 + int('rightLimits' in scene)
                for side, layer in enumerate(graph):
                    entries = [(i, v) for i, v in enumerate(scene['series']) if v.get('axis', 0) == side]
                    plots = layer.plot_list()
                    assert len(plots) == len(entries), (target, len(plots))
                    for actual, expected in [(layer.xlim, scene['limits'][:2]),
                                             (layer.ylim, scene['rightLimits'] if side else scene['limits'][2:])]:
                        np.testing.assert_allclose(actual, origin_axis_range(expected), rtol=1e-12)
                    for k, txt in ([('YR', scene['rightLabel'])] if side else
                                   [('XB', scene['xlabel']), ('YL', scene['ylabel'])]):
                        assert layer.label(k).text == txt, (k, layer.label(k).text, txt)
                        assert layer.label(k).get_float('fsize') == round(scene['textSize'] * 1.4)
                    legend = layer.label('Legend')
                    if scene['hideLegend']:
                        assert not legend or not legend.text
                    for (i, series), plot in zip(entries, plots):
                        for j, key in enumerate(('x', 'y')):
                            expected = np.array(series[key], dtype=float)
                            actual = np.array(sheet.to_list(2*i+j)[:len(expected)], dtype=float)
                            np.testing.assert_array_equal(actual, expected)
                        assert plot.color == tuple(bytes.fromhex(series['color'][1:])), (i, plot.color)
                        if series.get('width') == 0 or series.get('marker') not in (None, 'none'):
                            assert plot.symbol_kind == 20, (target, i, plot.symbol_kind)
                            assert plot.symbol_interior == (0 if series.get('marker') == 'hollow' else 8)
                            assert abs(plot.symbol_size - 2 * series.get('radius', 3)) < 1e-5
                        if not scene['hideLegend'] and series.get('label'):
                            assert legend and series['label'] in ''.join(legend.text.splitlines()), (target, i, legend and legend.text)
                print('verified', target.stem, 'layers', len(graph), 'exact XY', len(scene['series']), flush=True)


if __name__ == '__main__':
    check(*map(Path, sys.argv[1:]))
