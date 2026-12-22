"""Exercise the direct Origin bridge and reopen the output with OriginPro."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from origin_output import origin_session

source = (ROOT / 'prototype/src/origin.ps1').read_text(encoding='utf8')
command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand',
           base64.b64encode(source.encode('utf-16le')).decode('ascii')]
scene = {'xlabel': 'Time (h)', 'ylabel': 'Voltage (V)', 'limits': [0., 2., 1., 5.], 'grid': True,
         'series': [{'x': [0., 1., 2.], 'y': [2., 3., 4.], 'color': '#123456', 'width': 1., 'label': 'First'},
                    {'x': [0., 1., 2.], 'y': [3., 4., 5.], 'color': '#abcdef', 'width': 1., 'label': 'Second'}]}
if len(sys.argv)>2:
    command=[sys.argv[1],'--origin-direct']
    scene=json.loads(subprocess.check_output([sys.argv[1],'--analyze','aurbach',sys.argv[2],'{}']))['plots'][0]
    scene.update(grid=True,limits=[0.,max(scene['series'][0]['x'])*1.05,-.5,1.5])
with tempfile.TemporaryDirectory(dir=ROOT / 'build') as folder:
    target = Path(folder) / 'Graph.opju'
    request = {'scene': scene, 'target': str(target), 'templates': str(ROOT / 'templates')}
    run = subprocess.run(command+[target] if len(sys.argv)>2 else command, input=json.dumps(scene if len(sys.argv)>2 else request).encode('utf8'), capture_output=True, timeout=90)
    if run.returncode:
        raise RuntimeError(run.stderr.decode('utf8', 'replace'))
    with Image.open(target.with_suffix('.png')) as image:
        image.load()
        assert image.width == 2400
    import originpro as op
    with origin_session(op, RuntimeError):
        assert op.open(str(target), readonly=True)
        books = list(op.pages('w'))
        graphs = list(op.pages('g'))
        print('pages', [(b.name, b.lname) for b in books], [(g.name, g.lname) for g in graphs], flush=True)
        book = next(b for b in books if b.name == 'ESData')
        graph = next(g for g in graphs if g.name == 'EchemSpan')
        assert len(graph[0].plot_list()) == len(scene['series'])
        import numpy as np
        from plot_limits import origin_axis_range
        np.testing.assert_allclose(graph[0].xlim[:2],scene['limits'][:2],rtol=1e-12)
        if len(sys.argv)>2:
            for actual,limits in [(graph[0].xlim,scene['limits'][:2]),(graph[0].ylim,scene['limits'][2:])]:
                np.testing.assert_allclose(actual,origin_axis_range(limits),rtol=1e-12)
        assert graph[0].ylim[:2] == tuple(scene['limits'][2:])
        assert graph[0].label('XB').text == scene['xlabel']
        assert graph[0].label('YL').text == scene['ylabel']
        assert all(line['label'] in graph[0].label('Legend').text for line in scene['series'])
        graph.activate()
        assert op.lt_float('layer.x.grid.show') == 1
        for n, series in enumerate(scene['series']):
            assert book[0].to_list(2*n)[:len(series['x'])] == series['x']
            assert book[0].to_list(2*n+1)[:len(series['y'])] == series['y']
            assert graph[0].plot_list()[n].color == tuple(bytes.fromhex(series['color'][1:]))
        print('plots and all XY values match', flush=True)
    request['scene']['rightLimits'] = [0, 100]
    request['target'] = str(Path(folder) / 'unsupported' / 'Graph.opju')
    (Path(folder) / 'unsupported').mkdir()
    run = subprocess.run(command+[request["target"]] if len(sys.argv)>2 else command, input=json.dumps(scene if len(sys.argv)>2 else request).encode(), capture_output=True, timeout=30)
    assert run.returncode != 0 and not Path(request['target']).exists()
    print('incomplete right axis without a label or bound data rejected')
