"""Offline tests against synthetic local files only, without changing installed software."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def check(exe):
    config = json.loads((ROOT / 'prototype/tauri.conf.json').read_bytes())
    policies = dict((token.split()[0], token.split()[1:]) for token in
                    config['app']['security']['csp'].split(';') if token.strip())
    for key in ('default-src', 'frame-src', 'object-src', 'form-action', 'base-uri'):
        assert policies[key] == ["'none'"], key
    assert set(policies['connect-src']) <= {"'self'", "ipc:", "http://ipc.localhost"}
    expected = json.loads((ROOT / 'validation/distribution.json').read_bytes())
    for name in ('WebView2Loader.dll', 'EchemSpan.exe'):
        assert hashlib.sha256(exe.with_name(name).read_bytes()).hexdigest() == expected[name], name
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as d:
        work = Path(d)

        # Verify the pre-execution check without starting any modified binary.
        stage = work / 'stage'
        stage.mkdir()
        (stage / 'EchemSpan.exe').write_bytes(b'synthetic')
        (stage / 'WebView2Loader.dll').write_bytes(b'synthetic')
        preflight = subprocess.run([sys.executable, ROOT / 'validation/check_release_privacy.py',
                                    '--stage', stage], capture_output=True, timeout=30)
        assert preflight.returncode and b'Unreviewed WebView2 loader' in preflight.stderr

        def reject(*args, contains=None):
            result = subprocess.run([exe, *args], cwd=work, timeout=20, capture_output=True,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            assert result.returncode == 1 and not result.stdout, result.returncode
            assert result.stderr and os.fsencode(d) not in result.stderr
            assert b'synthetic-private' not in result.stderr
            if contains:
                assert contains in result.stderr, result.stderr[:90]

        for extension, route in [('ndax', 'long_ce'), ('xlsx', 'long_ce')]:
            source = work / ('synthetic-private.' + extension)
            with zipfile.ZipFile(source, 'w') as z:
                for i in range(10001):
                    z.writestr(str(i), b'')
            reject('--analyze', route, source, '{}', contains=b'Too many')
        for extension, limit, route in [('txt', 256, 'tafel'), ('cex', 1024, 'long_ce'),
                                        ('csv', 64, 'long_ce')]:
            source = work / ('synthetic-private.' + extension)
            # Seek-only file length test. No raw measurements or user files.
            with source.open('xb') as f:
                f.truncate((limit << 20) + 1)
            reject('--analyze', route, source, '{}', contains=b'limit')
            assert source.stat().st_size == (limit << 20) + 1
            source.unlink()

        # A complete export request must never replace an existing input.
        chi = ROOT / 'validation/batch-fixtures/group-a/sample.txt'
        result = subprocess.check_output([exe, '--analyze', 'tafel', chi, '{}'], cwd=work, timeout=20)
        request = work / 'synthetic.json'
        request.write_text(json.dumps({'route': 'tafel', 'samples': [
            {'name': 'Synthetic', 'data': json.loads(result), 'options': {'area': 1.13}}]}))
        out = work / 'synthetic-private-export.xlsx'
        created = subprocess.run([exe, '--xlsx', request, out], capture_output=True, cwd=work, timeout=20)
        assert not created.returncode, created.stderr
        assert zipfile.is_zipfile(out)
        before = out.read_bytes()
        reject('--xlsx', request, out)
        assert out.read_bytes() == before
    print('Verified offline policy, distribution hashes, input limits, diagnostics and no-clobber export.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', nargs='?', type=Path, default=ROOT / 'dist/EchemSpan.exe')
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    check(parser.parse_args().exe.resolve())
