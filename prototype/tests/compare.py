"""Compare the built prototype to the production Python analyzers, using local files."""
import argparse
import json
from pathlib import Path
from statistics import median
from unittest.mock import patch
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import zipfile

import numpy as np

project = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project))
import NewareNDA  # warm module imports before measuring raw-file analysis
import ndax_cache
from symmetric_cycling import read_symmetric

exe = project / 'prototype/bin/EchemSpan-Symmetric.exe'


def compare(path, rounds):
    durations, rust, probes = [], [], []
    for _ in range(rounds):
        ndax_cache.clear_cache()
        start = perf_counter()
        with patch("symmetric_native.read_records", return_value=None), patch("ndax_native.read_frame", return_value=None):
            ref = read_symmetric(path)
        durations.append((perf_counter()-start)*1000)
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'results.json'
            run([exe, '--verify', path, out], timeout=90, check=True)
            stats = json.loads(out.read_text())
            rust.append(stats['ms'])
            assert stats['skipped'] == ref.skipped_cycles
            points = np.loadtxt(out.with_suffix('.points.csv'), delimiter=',', skiprows=1)
            np.testing.assert_array_equal(points[:,0], ref.time_h)
            np.testing.assert_array_equal(points[:,1], ref.voltage_mv)
            cycles = np.genfromtxt(out.with_suffix('.cycles.csv'), delimiter=',', skip_header=1, ndmin=2)
            expected = [[c.number, c.stage, c.time_h, c.current_ma or np.nan,
                         c.first_mv, c.reverse_mv, c.polarization_mv] for c in ref.polarization]
            if expected:
                np.testing.assert_array_equal(cycles,expected)
            else:
                assert cycles.size == 0
            report = Path(tmp)/'webview.json'
            run([exe, '--probe', path, report], timeout=60, check=True)
            p = json.loads(report.read_text())
            assert 'error' not in p, p.get('error')
            assert p['points']==len(points) and p['cycles']==len(expected)
            assert p['size'][0] > 0 and p['plotted'] > 0
            if len(expected)>50:
                assert p['page2']=='51'
            probes.append(p)
    print(path.name, len(points),len(expected), 'exact match')
    print('Median ms', dict(python=median(durations), rust=median(rust),
          ready=median(p['startup'] for p in probes),
          load_and_draw=median(p['total'] for p in probes),
          canvas=median(v for p in probes for v in p['frames'])), flush=True)


def rejection_checks():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ('corrupt.ndax', 'incomplete.ndax', 'wrong.cex', 'unsupported.ndax'):
            path = root/name
            if name in ('incomplete.ndax','unsupported.ndax'):
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr("Step.xml", """<root><config><Step_Info>
                    <Step Step_ID="1" Step_Type="1"/><Step Step_ID="2" Step_Type="2"/>
                    <Step Step_ID="3" Step_Type="5"><Limit><Other><Start_Step Value="1"/></Other></Limit></Step>
                    </Step_Info></config></root>""")
                    if name.startswith('unsupported'):
                        for entry in ('data.ndc','data_step.ndc','data_runInfo.ndc'):
                            archive.writestr(entry,b'\x01\x00\x0e'+bytes(8189))
            else:
                path.write_bytes(b'broken')
            out = root/(name+'.json')
            assert run([exe,'--verify',path,out],timeout=10).returncode==1
            assert out.with_suffix('.err').is_file()
            assert not out.with_suffix('.points.csv').exists()
        print('4 invalid input checks passed')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('files',type=Path,nargs='+')
    parser.add_argument('--rounds',type=int,default=3)
    args=parser.parse_args()
    rejection_checks()
    for source in args.files:
        compare(source.resolve(),args.rounds)
