"""Reopen all three packaged OTPU exports and compare the complete XY columns."""
from pathlib import Path
import subprocess
import sys
import json
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from origin_output import origin_session


def verify(exe, ace, half):
    with TemporaryDirectory(dir=ROOT / 'build') as td:
        saved = []
        for route, path in [('aurbach', ace), ('long_ce', half), ('cycle_profiles', half)]:
            opts = {'from': 1, 'to': 3} if route == 'cycle_profiles' else {}
            raw = subprocess.run([exe, '--analyze', route, path, json.dumps(opts)],
                                 capture_output=True, timeout=40, check=True)
            data = json.loads(raw.stdout)
            scene = data['plots'][0]
            limits = []
            for key in ('x','y'):
                coords = [x for line in scene['series'] for x in line[key] if x is not None]
                lo, hi = min(coords), max(coords)
                pad = (hi-lo or 1)*.05
                limits.extend([lo-pad,hi+pad])
            scene.update(limits=limits, publication=True, route=route, plotIndex=0,
                         serif=True, textSize=19, grid=False)
            if route == 'aurbach':
                scene['ce'] = data['metrics'][0][1]
            target = Path(td) / (route + '.opju')
            result = subprocess.run([exe,'--origin-scene',target],input=json.dumps(scene).encode(),
                                    capture_output=True,timeout=120)
            assert result.returncode==0, (route,result.stderr.decode(errors='replace'))
            with Image.open(target.with_suffix('.png')) as im:
                im.load()
                assert im.width == 2400 and len(im.convert('RGB').resize((120,90)).getcolors(10800))>8
            saved.append((target,scene))
            print('saved',route,target.stat().st_size,flush=True)
        import originpro as op
        with origin_session(op, RuntimeError):
            for target,scene in saved:
                assert op.open(str(target),readonly=True)
                graph = op.find_graph('EchemSpan')
                assert graph and len(graph)==1 and len(graph[0].plot_list())==len(scene['series'])
                sheet = next(b[0] for b in op.pages('w') if b.lname=='EchemSpan Data')
                for i,line in enumerate(scene['series']):
                    for j,key in enumerate(('x','y')):
                        expected = np.array(line[key],dtype=float)
                        np.testing.assert_array_equal(sheet.to_list(i*2+j)[:len(expected)],expected)
                for key in ('Text','Text1','AurbachReservoir','AurbachCurrent','AurbachCycling'):
                    assert not graph[0].label(key), key
                print('reopened',target.stem,'exact XY',len(scene['series']),flush=True)


if __name__ == '__main__':
    verify(*map(Path,sys.argv[1:]))
