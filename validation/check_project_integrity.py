"""Exercise both project generations through the installed desktop import path.

Only synthetic files under build/ are used. Recompute ZIP CRCs independently
when changing content, so a failed import cannot be attributed to a stale CRC.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def digest(data):
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def check(exe):
    raw = (ROOT / 'validation/batch-fixtures/group-a/sample.txt').read_bytes()
    assert raw.startswith(b'SYNTHETIC')
    sample = dict(name='sample.txt', options={'auto': False, 'area': 1.13,
                  'bounds': [-.06, -.03, .03, .06]}, styles={}, revision=digest(raw))
    doc = dict(format='EchemSpan', version=1, route='tafel', active=0, samples=[sample])
    legacy_doc = dict(doc, samples=[dict(sample, revision='123-456')])
    legacy = {'input/0': raw, 'workspace.json': encode(legacy_doc)}
    workspace = encode(dict(doc, integrity={'version': 1}))
    files = {**legacy, 'workspace.json': workspace}
    entries = [{'name': k, 'size': len(b), 'sha256': digest(b)} for k, b in files.items()]
    manifest = dict(format='EchemSpan-integrity', version=1, project_version=1,
                    software_version='0.1.4', sample_count=1, source_bytes=len(raw), entries=entries)
    files['integrity.json'] = encode(manifest)
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as work:
        folder = Path(work).resolve()
        env = dict(os.environ, TEMP=str(folder), TMP=str(folder))

        def probe(case, members, valid=False):
            path = folder / (case + '.esproj')
            with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
                for key, data in members.items():
                    archive.writestr(key, data)
            before = digest(path.read_bytes())
            proc = subprocess.run([exe, '--import-probe', path], capture_output=True,
                                  timeout=45, env=env, cwd=folder)
            result = json.loads(proc.stdout)
            if valid:
                assert proc.returncode == 0 and result.get('project') == 'tafel', case
            else:
                assert proc.returncode != 0 and 'integrity' in result.get('error', '').lower(), case
            assert digest(path.read_bytes()) == before
            assert not list(folder.rglob('.echemspan-pending-*'))
            print('PASS', case)

        probe('old-workspace', legacy, True)
        probe('verified-workspace', files, True)
        modified = raw.replace(b'-54.', b'-64.', 1)
        assert modified != raw and len(modified) == len(raw)
        probe('modified-measurement', {**files, 'input/0': modified})
        probe('modified-settings', {**files, 'workspace.json': workspace.replace(b'1.13', b'1.14')})
        probe('missing-manifest', {k:v for k,v in files.items() if k != 'integrity.json'})
        probe('missing-marker', {**files, 'workspace.json': legacy['workspace.json']})
        probe('incorrect-total', {**files, 'integrity.json': encode(dict(manifest, source_bytes=len(raw)+1))})
        probe('unexpected-entry', {**files, 'input/2': raw})
        probe('duplicate-record', {**files, 'integrity.json': encode(dict(manifest, entries=entries[:1]*2))})


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path, nargs='?', default=ROOT / 'dist/EchemSpan.exe')
    check(parser.parse_args().exe.resolve())
