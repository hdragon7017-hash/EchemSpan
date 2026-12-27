"""Reopen native two-page Origin exports and compare all source and fit data."""
from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from origin_output import origin_session
from tafel_analyzer import LinearFit
from tafel_origin_export import _axis_limits, _fit_segments


def generate(exe, path, options):
    a = json.loads(subprocess.check_output([exe, '--analyze', 'tafel', path, json.dumps(options)]))
    return dict(source=path.name, area=options.get('area', 1.13),
                measured=a['tables'][0]['rows'], fits=[row[1:] for row in a['tables'][1]['rows']],
                cross=[m[1] for m in a['metrics']])


def export(exe, payload, target, ok=True):
    result = subprocess.run([exe, '--tafel-origin', target], capture_output=True, timeout=140,
                            input=json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf8'))
    assert result.returncode == (0 if ok else 1), result.stderr.decode('utf8', 'replace')
    if not ok:
        assert result.stderr
        return
    assert target.stat().st_size > 1024
    with Image.open(target.with_suffix('.png')) as im:
        im.load()
        assert im.width == 2800 and im.height > 400
        for x in [0, 1400]:
            panel = im.crop((x, 0, x+1400, im.height)).convert("RGB").resize((150, 100))
            assert len(panel.getcolors(15000)) > 24
        if os.getenv('ECHEMSPAN_QA_PREVIEW') == '1':
            im.thumbnail((1260, 600))
            im.save(ROOT / 'build' / ('native-tafel-' + target.stem + '.png'))


def check_book(op, path, payload):
    from check_origin_style import graph_geometry
    assert op.open(str(ROOT / 'templates/TafelOrigin.opju'), readonly=True)
    defaults = {name: graph_geometry(op, op.find_graph(name)) for name in ('TafelMeasured', 'TafelFit')}
    assert op.open(str(path), readonly=True)
    original = np.array(payload['measured'])
    potential, current, log = original.T
    e, y, density = payload['cross']
    measured = op.find_graph('TafelMeasured')
    fitted = op.find_graph('TafelFit')
    assert len(measured) == len(fitted) == 1
    assert len(measured[0].plot_list()) == 1
    assert len(fitted[0].plot_list()) == 7
    colors = payload.get('colors') or json.loads((ROOT / 'templates/ThesisStyle/ThesisStyle.json').read_bytes())['colors']
    expected_colors = [tuple(bytes.fromhex(c[1:])) for c in colors]
    assert measured[0].plot_list()[0].color == expected_colors[0], measured[0].plot_list()[0].color
    for i, slot in enumerate([1, 2, 1, 2, 3]):
        assert fitted[0].plot_list()[i].color == expected_colors[slot], (i, fitted[0].plot_list()[i].color)
    data = op.find_sheet('w', '[Data]Curve')
    observations = op.find_sheet('w', '[Data]FitObservations')
    results = op.find_sheet('w', '[Data]Results')
    assert data.cols == 13 and observations.cols == 4
    expected = {0: potential, 1: log, 6: current, 7: [e], 8: [y]}
    summary = [payload['area'], e, density, y, len(potential)]
    fx, fy = [e], [y]
    for i, row in enumerate(payload['fits']):
        branch = LinearFit(*row)
        x0, y0, extra_x, extra_y = _fit_segments(branch, e)
        mask = (potential >= x0[0]) & (potential <= x0[1])
        assert int(mask.sum()) == branch.count
        expected.update({2+2*i: x0, 3+2*i: y0, 9+2*i: extra_x, 10+2*i: extra_y})
        for j, values in enumerate((potential[mask], log[mask])):
            np.testing.assert_array_equal(observations.to_list(2*i+j), values)
        fx.extend(x0)
        fy.extend(y0 + list(log[mask]))
        summary.extend([*x0, *row[:4]])
        plot = fitted[0].plot_list()[5+i]
        assert plot.color == (139, 150, 159), plot.color
        assert plot.symbol_kind == 2 and plot.symbol_interior == 2
        assert abs(plot.symbol_size-5.5) < 1e-6
    for col, values in expected.items():
        stored = np.asarray(data.to_list(col), dtype=float)
        np.testing.assert_array_equal(stored[:len(values)], values)
        assert np.isnan(stored[len(values):]).all(), (col, stored[-3:])
    raw = results.to_list(1)
    assert raw[0] == payload['source'], raw[:3]
    np.testing.assert_array_equal(np.array(raw[1:], dtype=float), summary)
    assert results.to_list(0)[-1] == 'Anodic point count'
    assert results.to_list(2)[1:4] == ['cm^2', 'V', 'mA/cm^2']
    for page in [measured, fitted]:
        geometry = graph_geometry(op, page)
        assert geometry == defaults[page.name], (page.name, geometry, defaults[page.name])
        layer = page[0]
        page.activate()
        layer.activate()
        font = op.lt_float('font(Times New Roman)')
        assert font > 0
        for axis in ['x', 'y']:
            for key, expected_value in [('thickness', 3), ('ticklength', 8),
                                        ('label.pt', 25), ('label.bold', 1),
                                        ('label.font', font)]:
                actual_value = op.lt_float(f'layer.{axis}.{key}')
                assert abs(actual_value - expected_value) < .01, (page.name, axis, key, actual_value)
        for key in ['XB', 'YL']:
            assert layer.label(key).get_float('fsize') == 35
            assert op.lt_float(key + '.font') == font, (page.name, key, 'font')
        for index in range(1, 2 if page == measured else 5):
            layer.lt_exec(f'range verifyPlot = !{index};get verifyPlot -w verifyWidth;')
            assert abs(op.lt_float('verifyWidth') - 1500) < .1, (page.name, index)
    assert 'Measured' in fitted[0].label('MeasuredKey').text
    assert 'corr' in fitted[0].label('Text').text
    assert 'Sample)' not in measured[0].label('Legend').text
    dx = .07*(max(fx)-min(fx))
    span = max(fy)-min(fy)
    np.testing.assert_allclose(fitted[0].xlim, _axis_limits(min(fx)-dx, max(fx)+dx, divisions=6), rtol=1e-13)
    np.testing.assert_allclose(fitted[0].ylim, _axis_limits(min(fy)-.46*span, max(fy)+.20*span, divisions=6), rtol=1e-13)
    print('exact source, fits, observations and results', path.stem, len(potential),
          [int(branch[3]) for branch in payload['fits']], flush=True)

def check(exe, real):
    synthetic = ROOT / 'samples/synthetic_chi_case1.txt'
    manual = dict(area=1.13, auto=False, bounds=[-.06, -.03, .03, .06])
    with TemporaryDirectory(dir=ROOT / 'build') as td:
        folder = Path(td)
        outputs = []
        for index, (source, opts) in enumerate([(real, {}), (synthetic, manual)]):
            query = generate(exe, source, opts)
            if index:
                query['colors'] = ['#EB8182', '#FEB48A', '#FEB8F9', '#97B4CD']
            target = folder / ('实测' if not index else '合成')
            target = target.with_suffix('.opju')
            for bad in [dict(query, colors=['invalid']*4), dict(query, area=1.5), dict(query, cross=[0., 0., 1.])]:
                export(exe, bad, target, False)
                assert not target.exists() and not target.with_suffix('.png').exists()
            export(exe, query, target)
            print('saved', target.stem, target.stat().st_size, flush=True)
            before = [p.read_bytes() for p in (target, target.with_suffix('.png'))]
            export(exe, query, target, False)
            assert before == [p.read_bytes() for p in (target, target.with_suffix('.png'))]
            outputs.append((target, query))
        import originpro as op
        with origin_session(op, RuntimeError):
            for path, query in outputs:
                check_book(op, path, query)


if __name__ == '__main__':
    check(*map(Path, sys.argv[1:]))
