"""Run eight hidden WebView2 checks on local experimental files."""
import argparse
import base64
import io
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from symmetric_native import ENGINE


def check(route, path):
    proc = subprocess.run([ENGINE, '--workspace-probe', route, path.resolve()],
                          capture_output=True, timeout=60, check=True,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    result = json.loads(proc.stdout)
    assert result.get('projectMatch'), (route, result.get('error'))
    assert result['paperSize']==[3360,1950], route
    layout=result['layoutCheck']
    assert layout['form'] and layout['rows']==1 and layout['width']>=280 and not layout['overflow'], layout
    assert layout['detail']==min(80,result['tables'][0]), layout
    figure=result['figureCheck']
    assert figure['width']==576 and figure['height']==432 and figure['svg']>500, figure.keys()
    with Image.open(io.BytesIO(base64.b64decode(figure['image'].split(',')[1]))) as preview:
        assert preview.width>200 and len(preview.convert('RGB').resize((96,96)).getcolors(9216))>8
    if route=='tafel':
        assert layout.get('metadata') is True
        assert figure['png']==[3600,2700,23622] and figure['pdf']>1000 and figure['zoomExport'] and figure['preview']==3600
        assert figure['points'][1:]==[120,120,1], figure['points']
    if route in ('aurbach','long_ce','cycle_profiles'):
        assert figure['graphs']==(1 if route=='aurbach' else 2)
        sheets=dict(figure['sheets'])
        key={'aurbach':'Steps','long_ce':'Cycles','cycle_profiles':'BranchData'}[route]
        assert sheets[key]>0 and all(count>0 for count in sheets.values()), sheets
    if route == 'tafel':
        trend = result['trendCheck']
        assert trend['samples'] == trend['summaries'] == trend['included'] == 1
        assert not trend['overflow'] and trend['vectorBytes'] > 1000
        with Image.open(io.BytesIO(base64.b64decode(trend['image'].split(',')[1]))) as chart:
            assert chart.width >= 1120 and len(chart.convert('RGB').resize((96,96)).getcolors(9216)) > 8
    assert result['changed'] and result['restored'], route
    assert result['csv'] > 100 and result['tables'][0] > 0 and result['plots'][0] > 0, route
    prefix, body = result['image'].split(',', 1)
    assert prefix == 'data:image/png;base64'
    with Image.open(io.BytesIO(base64.b64decode(body, validate=True))) as image:
        image.load()
        assert image.format == 'PNG' and min(image.size) > 100
        assert len(image.convert('RGB').resize((96, 96)).getcolors(9216)) > 8
        print(route, image.size, result['plots'], result['tables'], result['csv'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('tafel', 'aurbach', 'half', 'symmetric', 'cycling', 'rate'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    for route, path in [('tafel', args.tafel), ('aurbach', args.aurbach),
                        ('long_ce', args.half), ('cycle_profiles', args.half),
                        ('symmetric_cycle', args.symmetric), ('symmetric_rate', args.symmetric),
                        ('full_cycling', args.cycling), ('full_rate', args.rate)]:
        check(route, path)
