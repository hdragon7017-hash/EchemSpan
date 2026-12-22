"""Run the installed WebView2 paths with only the EXE, loader and OS on PATH."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from validation.check_legacy_pending import make_project
from tafel_project import read_project, write_project


def verify(exe, source):
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as staging:
        base = Path(staging).resolve()
        package = base / 'app'
        package.mkdir()
        engine = package / 'EchemSpan.exe'
        shutil.copy2(exe, engine)
        shutil.copy2(exe.with_name('WebView2Loader.dll'), package)
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('ECHEMSPAN_', 'PYTHON', 'QT_', 'VIRTUAL_ENV'))}
        win = Path(os.environ['SystemRoot'])
        env['PATH'] = os.pathsep.join(map(str, (win / 'System32', win, win / 'System32/WindowsPowerShell/v1.0')))
        def run(*args):
            p = subprocess.run([engine, *args], env=env, cwd=package, timeout=120, capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            if p.returncode:
                raise AssertionError((args, p.returncode, p.stdout[:350].decode('utf8','replace'),p.stderr[:350].decode('utf8','replace')))
            obj = json.loads(p.stdout)
            assert not obj.get('error'), (args, obj.get('error'))
            return obj

        home = run('--self-test')
        assert len(home['routes'])==8 and not home['overflow']
        assert not any('经典' in text or 'classic' in text.lower() for text in home['labels'])
        classic = run('--classic-probe')
        assert classic['classicLayout'] and classic['routes']==home['routes'] and not classic['overflow']
        print('Native classic layout: eight methods, inspector, batch table and figure preview passed.',flush=True)
        print('Isolated native home, offline guide, eight methods, demo, project, Excel and vector PDF passed.',flush=True)

        folder=base/'导入'
        sub=folder/'测量'
        sub.mkdir(parents=True)
        chi = sub / 'Sample-Test.txt'
        shutil.copy2(source, chi)
        csv = folder/'循环.csv'
        csv.write_text('Cycle,Discharge Capacity (mAh),Charge Capacity (mAh)\n1,1,0.99\n2,2,1.88\n4,1,0.96\n',encoding='utf-8-sig')
        sheet = folder / '效率.xlsx'
        wb = Workbook()
        ws = wb.active
        ws.append(['cycle','CE (%)'])
        for i, v in enumerate([.99,.97,.94,.84,.77,.68,.54,.47,.46,.42,.32],1):
            ws.append([i,v])
            ws.cell(i+1,2).number_format='0.0%'
        wb.save(sheet)
        (folder/'~$效率.xlsx').write_bytes(b'lock')
        (folder/'unrelated.pdf').write_bytes(b'ignored')
        legacy=make_project(folder/'混合批次.tafelproj')
        start={p:hashlib.sha256(p.read_bytes()).digest() for p in folder.rglob('*') if p.is_file()}
        mixed=run('--import-probe',folder,chi)
        assert len(mixed['records'])==3 and mixed['ignored']==3 and not mixed['missed'], mixed
        assert sorted(r[4] for r in mixed['records'])==['long_ce','long_ce','tafel'],mixed
        assert all(r[3] in ['已分析','Analyzed'] for r in mixed['records']), mixed
        print('Recursive mixed folder: 3 valid inputs, shared selection deduplicated, 3 non-data files skipped.',flush=True)
        summaries = run('--workspace-probe','long_ce',csv,sheet)
        assert summaries['projectMatch'] and summaries['compareCheck']['series']==2
        assert sorted(summaries['compareCheck']['points'])==[3,11] and summaries['compareCheck']['width']>0
        print('Summary CSV/XLSX, full-precision project round trip and comparison',summaries['compareCheck'],flush=True)
        raw = run('--analyze','tafel_preview',chi,'{"area":1.13}')
        assert not raw['metrics'] and len(raw['plots'][0]['series'])==1
        for x, i, y in raw['tables'][0]['rows']:
            assert math.isclose(y,math.log10(abs(i)*1000/1.13),abs_tol=1e-14,rel_tol=1e-14)
        print('Unfitted raw measurements', len(raw['tables'][0]['rows']),flush=True)
        copy = base / 'Second.txt'
        shutil.copy2(chi,copy)
        view = run('--workspace-probe','tafel',chi,copy)
        assert view['projectMatch'] and view['selectionCheck'] and view['compareCheck']['series']==6,view.get('compareCheck')
        assert view['trendCheck']['included']==2
        print('Tafel live selection, overlay, fit and trend',view['compareCheck'],flush=True)
        restored=run('--workspace-probe','tafel',legacy)
        assert restored['projectMatch'] and restored['failed']==5
        assert [x['hasData'] if x else None for x in restored['pending']]==[True,None,True,True,False,False]
        assert all(restored['tableRows'][:4]) and restored['tableRows'][-2:]==[0,0]
        only=read_project(legacy)
        only['single']=None
        only['batch']['rows']=only['batch']['rows'][-2:]
        empty=base/'只有导入失败.tafelproj'
        write_project(empty,only)
        review=run('--workspace-probe','tafel',empty)
        assert review['failed']==2 and review['projectMatch'] and review['tableRows']==[0,0]
        assert all(x['status']=='导入失败' for x in review['pending'])
        assert start == {p:hashlib.sha256(p.read_bytes()).digest() for p in folder.rglob('*') if p.is_file()}
        print('Incomplete and all-failed legacy batches retained without manufactured fits. All sources unchanged.',flush=True)
        assert {p.name for p in package.iterdir()}=={'EchemSpan.exe','WebView2Loader.dll'}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('chi',type=Path)
    args=parser.parse_args()
    verify(args.exe.resolve(),args.chi.resolve())
