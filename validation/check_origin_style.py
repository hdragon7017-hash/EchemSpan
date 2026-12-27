"""Reopen synthetic Origin exports and verify style and numerical content.

Examples, from the repository root, using an isolated native candidate::

    .venv/Scripts/python validation/check_origin_style.py EXE --mode quick
    .venv/Scripts/python validation/check_origin_style.py EXE --mode full

Run serially, with no other Origin automation session. No experimental files
are read. ``--routes`` and ``--plot-index`` permit targeted reruns.
"""
import argparse
import json
import math
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'validation'))
from synthetic_cells import generate
from plot_limits import origin_axis_range

ROUTES = ('tafel', 'aurbach', 'long_ce', 'cycle_profiles', 'symmetric_cycle',
          'symmetric_rate', 'full_cycling', 'full_rate')
STYLE = json.loads((ROOT / 'templates/ThesisStyle/ThesisStyle.json').read_text(encoding='utf8'))


def graph_geometry(op, graph):
    """Read page size, aspect lock and layer bounds in each layer's original units."""
    graph.activate()
    fields = ('page.width', 'page.height', 'page.kar', 'layer.unit',
              'layer.left', 'layer.top', 'layer.width', 'layer.height')
    result = []
    for layer in graph:
        layer.activate()
        values = tuple(op.lt_float(key) for key in fields)
        assert all(math.isfinite(v) for v in values) and min(*values[:2], *values[-2:]) > 0, values
        result.append(values)
    return result


def reference_geometry(op, route, scene):
    """Use this Origin installation's native line graph geometry."""
    graph = op.new_graph(template='line')
    try:
        if scene.get('rightLimits'):
            graph.add_layer(2)
        return graph_geometry(op, graph)
    finally:
        graph.destroy()


def label_contains(layer, name, expected):
    label = layer.label(name)
    assert label and expected in label.text, (name, expected, label and label.text)
    assert abs(label.get_float('fsize') - STYLE['title_pt']) < .01, (name, label.get_float('fsize'))


def assert_style(op, graph, scene, route):
    """Check the saved editable graph, with explicit scene overrides honored."""
    graph.activate()
    left = graph[0]
    left.activate()
    font = op.lt_float('font(Times New Roman)')
    assert font > 0, 'Times New Roman unavailable'
    for side, layer in enumerate(graph):
        layer.activate()
        axes = ('y2',) if side else ('x', 'y')
        if route == 'full_cycling' and scene.get('plotIndex', 0) == 0:
            assert scene['rightLabel'] == 'Coulombic efficiency (%)'
            assert not scene.get('grid'), 'unexpected full-cell cycling grid'
            for axis in axes:
                assert op.lt_float(f'layer.{axis}.ticks') == 10, (route, side, axis, 'outward ticks')
            for axis in ('x', 'y', 'x2', 'y2'):
                assert op.lt_float(f'layer.{axis}.grid.show') == 0, (route, side, axis, 'grid')
        for axis in axes:
            for suffix, value in [('thickness', STYLE['frame_pt']), ('label.pt', STYLE['tick_pt']),
                                  ('label.bold', 1), ('label.font', font),
                                  ('ticklength', STYLE['tick_length_pt'])]:
                actual = op.lt_float(f'layer.{axis}.{suffix}')
                assert abs(actual-value) < .01, (route, side, axis, suffix, actual, value)
        for title, value in ([('YR', scene['rightLabel'])] if side else
                             [('XB', scene['xlabel']), ('YL', scene['ylabel'])]):
            label_contains(layer, title, value)
            assert op.lt_float(title+'.font') == font, (route, title, 'font')
        legend = layer.label('Legend')
        if legend and legend.text:
            # The publication renderer reduces type for longer legends.
            count = sum(1 for line in scene['series']
                        if line.get('axis', 0) == side and line.get('label') and line['x'])
            expected = min(STYLE['legend_pt'], max(12, 110 // count)) if count else STYLE['legend_pt']
            actual = legend.get_float('fsize')
            assert abs(actual-expected) < .01, (route, side, 'legend', actual, expected)
            assert op.lt_float('Legend.font') == font, (route, side, 'legend font')
        lines = [line for line in scene['series'] if line.get('axis', 0) == side and line['x']]
        plots = layer.plot_list()
        assert len(lines) == len(plots), (route, side, len(lines), len(plots))
        for i, (line, plot) in enumerate(zip(lines, plots), 1):
            assert plot.color == tuple(bytes.fromhex(line['color'][1:])), (route, side, i, plot.color, line['color'])
            marker = line.get('marker') not in (None, 'none')
            if marker or line.get('width') == 0:
                assert plot.symbol_kind == {'hollow': 2, 'x': 7}.get(line.get('marker'), 20), (route, side, i, plot.symbol_kind)
                assert abs(plot.symbol_size - 2*line.get('radius', 7.5)) < .01, (route, side, i, plot.symbol_size)
                assert plot.symbol_interior == {'hollow': 1, 'x': 0}.get(line.get('marker'), 8)
            if line.get('width', 3) != 0:
                layer.lt_exec(f'range verifyPlot = !{i};get verifyPlot -w verifyWidth;')
                actual = op.lt_float('verifyWidth')
                assert abs(actual-500*line.get('width', 3)) < .1, (route, side, i, actual, line.get('width'))
    left.activate()
    assert abs(op.lt_float('layer.x2.thickness')-STYLE['frame_pt']) < .01, (route, 'top frame')
    if route in ('full_cycling', 'full_rate') and scene.get('plotIndex', 0) == 1:
        for axis in ('x', 'y'):
            assert op.lt_float(f'layer.{axis}.showaxes') == 3, (route, axis, 'opposite border')
            assert op.lt_float(f'layer.{axis}2.ticks') == 0, (route, axis, 'opposite ticks')
            ticks = op.lt_float(f'layer.{axis}.ticks')
            assert math.isfinite(ticks) and ticks != 0, (route, axis, 'primary ticks', ticks)
            assert op.lt_float(f'layer.{axis}.grid.show') == 0, (route, axis, 'grid')
    # All single-layer graphs use the same title anchors with native geometry.
    if len(graph) == 1:
        layout = STYLE['layouts']['standard']
        for title, key in [('XB', 'title_x'), ('YL', 'title_y')]:
            obj = left.label(title)
            for coordinate, expected, limits in zip(('x', 'y'), layout[key], (left.xlim, left.ylim)):
                actual = (obj.get_float(coordinate)-limits[0])/(limits[1]-limits[0])
                assert math.isfinite(actual) and abs(actual-expected) < .025, (route, title, coordinate, actual, expected)


def assert_data(graph, sheet, scene, route):
    assert len(graph) == 1+int(bool(scene.get('rightLimits'))), (route, 'layers')
    for i, line in enumerate(scene['series']):
        for j, key in enumerate(('x', 'y')):
            expected = np.asarray(line[key], dtype=float)
            actual = np.asarray(sheet.to_list(2*i+j)[:len(expected)], dtype=float)
            np.testing.assert_array_equal(actual, expected, err_msg=f'{route} series {i} {key}')
    for side, layer in enumerate(graph):
        for actual, expected in ((layer.xlim, scene['limits'][:2]),
                                 (layer.ylim, scene['rightLimits'] if side else scene['limits'][2:])):
            np.testing.assert_allclose(actual, origin_axis_range(expected), rtol=1e-12)


def fixtures(folder):
    result = generate(folder / 'synthetic')
    result['tafel'] = ROOT / 'validation/batch-fixtures/group-a/sample.txt'
    return {'tafel': result['tafel'], 'aurbach': result['ace'], 'long_ce': result['half'],
            'cycle_profiles': result['half'], 'symmetric_cycle': result['symmetric'],
            'symmetric_rate': result['symmetric'], 'full_cycling': result['full_cycling'],
            'full_rate': result['full_rate']}


def quick(exe, mapping, selected, index):
    import originpro as op
    from origin_output import origin_session
    with TemporaryDirectory(dir=ROOT/'build', prefix='origin-style-') as td:
        root = Path(td)
        outputs = []
        for route in selected:
            payload, target = root/f'{route}.json', root/f'{route}.opju'
            subprocess.run(['node', str(ROOT/'validation/native_quick_origin.cjs'), str(exe), route,
                            str(mapping[route]), str(payload), str(index)], check=True, timeout=180)
            scene = json.loads(payload.read_text(encoding='utf8'))
            request = json.dumps(scene, ensure_ascii=False, allow_nan=False).encode('utf8')
            run = subprocess.run([str(exe), '--origin-direct', str(target)], input=request,
                                 capture_output=True, timeout=300)
            assert run.returncode == 0, (route, run.stderr.decode('utf8', 'replace'))
            with Image.open(target.with_suffix('.png')) as image:
                image.load()
                assert image.width == 2400 and image.height > 0
                if os.getenv('ECHEMSPAN_QA_PREVIEW') == '1':
                    image.save(ROOT/'build'/f'origin-style-quick-{route}-{index}.png')
            if os.getenv('ECHEMSPAN_SYNTHETIC_REVIEW'):
                dest = Path(os.environ['ECHEMSPAN_SYNTHETIC_REVIEW'])
                dest.mkdir(parents=True, exist_ok=True)
                for suffix in ('.opju', '.png'):
                    shutil.copyfile(target.with_suffix(suffix), dest / f'quick-{route}-{index}{suffix}')
            outputs.append((route, target, scene))
        # originpro cannot reuse its process-global COM connection after exit.
        with origin_session(op, RuntimeError):
            for route, target, scene in outputs:
                defaults = reference_geometry(op, route, scene)
                assert op.open(str(target), readonly=True)
                graph = op.find_graph('EchemSpan')
                sheet = op.find_sheet('w', '[ESData]1')
                assert graph and sheet, route
                geometry = graph_geometry(op, graph)
                assert geometry == defaults, (route, geometry, defaults)
                assert_data(graph, sheet, scene, route)
                assert_style(op, graph, scene, route)
                print('verified quick', route, 'plot', index, 'all source coordinates and style', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('--mode', choices=['quick', 'full'], default='quick')
    parser.add_argument('--routes', choices=ROUTES, nargs='+', default=ROUTES)
    parser.add_argument('--plot-index', type=int, default=0)
    parser.add_argument('--classic-layout', action='store_true')
    args = parser.parse_args()
    with TemporaryDirectory(dir=ROOT/'build', prefix='origin-fixtures-') as td:
        mapping = fixtures(Path(td))
        if args.mode == 'quick':
            quick(args.exe.resolve(), mapping, args.routes, args.plot_index)
        else:
            if 'tafel' in args.routes:
                subprocess.run([sys.executable, str(ROOT/'validation/check_tafel_origin_native.py'),
                                str(args.exe.resolve()), str(mapping['tafel'])], check=True, timeout=600)
            # OriginPro cannot reinitialise a COM connection after op.exit().
            # Use a separate process for each complete project.
            for route in (r for r in args.routes if r != 'tafel'):
                command = [sys.executable, str(ROOT/'validation/check_origin_workflow.py'),
                           str(args.exe.resolve()), str(mapping['aurbach']), str(mapping['long_ce']),
                           str(mapping['symmetric_cycle']), str(mapping['full_cycling']),
                           str(mapping['full_rate']), '--single-process', '--routes', route]
                if args.classic_layout:
                    command.append('--classic-layout')
                subprocess.run(command, check=True, timeout=900)
