"""Audit a Git tree and optional Windows ZIP. Use a private denylist for local identifiers."""
import argparse
import io
import json
import sys
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args, **kwargs):
    return subprocess.check_output(['git', *args], cwd=ROOT, **kwargs)



BASE = '07efbc2ff7efebd1c34e063f0e9d395cf92424e0'
MANIFEST = 'validation/reviewed-assets.json'
PAIR = ('EchemSpan.exe', 'WebView2Loader.dll')
HOOKS = {'.githooks/pre-commit', '.githooks/pre-push'}
TEXT = set('.cjs .cmd .css .gitignore .html .js .json .lock .md .ps1 .py .rs .spec .toml .yml'.split())
DOCS = {'.gitattributes', 'requirements.txt', 'requirements-lock.txt', 'requirements-dev.txt', 'WindowsVersionInfo.txt'}
BIN = {'dist/' + n for n in PAIR} | {
    'prototype/bin/EchemSpan-Symmetric.exe', 'prototype/bin/WebView2Loader.dll',
    'prototype/bin/echemspan_compute.dll'}
PROFILE = re.compile(rb'(?i)(?:[a-z]:[/\\]+(?:users|documents and settings)[/\\]+|/(?:home|Users)/[\w.-]+/|BTS\d{2,}-\d+-\d+-\d+)')
DRIVE = re.compile(rb'(?i)(?<![a-z])[a-z]:[/\\](?!/)[\w.\x80-\xff -]{2,}[/\\]')
MAIL = re.compile(rb'(?i)[\w.+-]+@(?!(?:[\w.-]+\.)?(?:example\.(?:org|com|net)|users\.noreply\.github\.com)\b)[\w.-]+\.[a-z]{2,}')
DATA = re.compile(rb'(?m)^(?:[ \t]*[-+.\dEe]+(?:[,;\t ]+[-+.\dEe]+)+[ \t]*\r?\n){5}')


def markers(deny=None):
    terms = [str(ROOT), str(Path.home())]
    local = ROOT / 'build' / 'deny-local.txt'
    for file in [local if local.exists() else None, deny]:
        if file:
            terms.extend(s.strip() for s in file.read_text('utf-8-sig').splitlines() if s.strip())
    return tuple(t.encode(enc).lower() for s in terms for t in {s, s.replace('\\', '/')}
                 for enc in ('utf8', 'utf-16-le'))


def legacy_paths(value):
    # Only allow known mock roots in the existing test suite.
    allowed = {'C:/synthetic/', 'C:/raw/', 'C:/old/', 'Z:/missing/', 'D:/data/',
               'C:/data/', 'D:/test/', 'D:/CE/', 'D:/全电池/', 'D:/数据/', 'D:/对称/'}
    return all(p.decode('utf8', 'replace').replace('\\', '/') in allowed for p in DRIVE.findall(value))


def inspect_bytes(raw, private, binary=False, test=False, fixture=False):
    lower = raw.lower()
    if any(m in lower for m in private):
        return 'local identifier'
    for value in (raw, raw.replace(b'\0', b'')) if binary else (raw,):
        if PROFILE.search(value) or MAIL.search(value):
            return 'profile, email or instrument identifier'
        if DRIVE.search(value) and not (test and legacy_paths(value)):
            return 'absolute path'
    if not binary:
        if b'\0' in raw or raw.startswith((b'PK\x03\x04', b'MZ', b'version https://git-lfs.')):
            return 'unexpected binary or pointer'
        try:
            raw.decode('utf8')
        except UnicodeDecodeError:
            return 'expected UTF-8 text'
        if not fixture and DATA.search(raw):
            return 'unreviewed numeric table'
    return None


def reviewed(name):
    path = PurePosixPath(name)
    return (path.suffix.lower() in {'.png', '.ico', '.opju', '.otpu', '.svg'}
            or (path.suffix.lower() in {'.csv', '.txt'} and not
                name in DOCS)
            or name.startswith(('templates/', 'samples/', 'validation/batch-fixtures/',
                                'validation/import-fixtures/', 'validation/batch-expected.')))


def audit_file(name, raw, approved, private):
    path = PurePosixPath(name)
    ext = path.suffix.lower()
    if path.name == '.env' or path.name.startswith('.env.') or ext in {'.ndax', '.cex', '.xls', '.xlsx', '.zip', '.esproj', '.tafelproj'}:
        return 'private file type'
    fixture = reviewed(name)
    if fixture:
        if hashlib.sha256(raw).hexdigest() != approved.get(name):
            return 'manual review required'
        if ext in {'.txt', '.csv'} and not raw.lower().startswith(b'synthetic'):
            return 'unmarked fixture'
    if name not in BIN | HOOKS | DOCS and path.name != '.gitignore' and ext not in TEXT and ext not in {'.png', '.ico', '.opju', '.otpu', '.svg', '.csv', '.txt'}:
        return 'unapproved file type or location'
    binary = name in BIN or ext in {'.png', '.ico', '.opju', '.otpu'}
    test = name.startswith(('prototype/tests/', 'tests/', 'validation/check_')) or name == 'validation/check_release_privacy.py'
    return inspect_bytes(name.encode(), private) or inspect_bytes(raw, private, binary, test, fixture)


def package(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name in PAIR:
            info = zipfile.ZipInfo('EchemSpan/' + name)
            info.create_system = 0
            z.writestr(info, entries['dist/' + name], zipfile.ZIP_DEFLATED, compresslevel=9)
    return out.getvalue()


def check(tree, archive=None, deny=None, make=None, seen=None):
    private = markers(deny)
    # Read only tracked bytes, never the surrounding experiment directories.
    entries = {}
    for row in git('ls-tree', '-rz', tree).split(b'\0'):
        if row:
            fields, name = row.split(b'\t', 1)
            if fields.split()[0] not in (b'100644', b'100755'):
                raise ValueError('Links and submodules require review')
            entries[name.decode()] = fields.split()[-1]
    ids = list(dict.fromkeys(entries.values()))
    data = git('cat-file', '--batch', input=b'\n'.join(ids) + b'\n')
    content = {}
    offset = 0
    for oid in ids:
        end = data.index(b'\n', offset)
        key, kind, size = data[offset:end].split()
        if key != oid or kind != b'blob':
            raise ValueError('Unexpected tree entry')
        offset = end + 1 + int(size)
        content[key] = data[end+1:offset]
        offset += 1
    files = {name: content[oid] for name, oid in entries.items()}
    if MANIFEST not in files and tree != BASE:
        raise ValueError('Asset inventory missing')
    approved = json.loads(files[MANIFEST] if MANIFEST in files else (ROOT / MANIFEST).read_bytes())
    if set(approved) != {n for n in files if reviewed(n)}:
        raise ValueError('Review the asset inventory')
    for name, raw in files.items():
        key = (name, entries[name], approved.get(name))
        if seen is not None and key in seen:
            continue
        reason = audit_file(name, raw, approved, private)
        if seen is not None and not reason:
            seen.add(key)
        if reason:
            ref = hashlib.sha256(name.encode()).hexdigest()[:10]
            raise ValueError(f'{reason} (file ID {ref})')
    if make or archive:
        if files['dist/EchemSpan.exe'] != files['prototype/bin/EchemSpan-Symmetric.exe']:
            raise ValueError('Stale distribution')
        payload = package(files)
        if make:
            with make.open('xb') as stream:
                stream.write(payload)
            archive = make
        actual = archive.read_bytes()
        if actual != payload:
            # The already published v0.1.1 used different ZIP timestamps.
            if hashlib.sha256(actual).hexdigest() != '78af94edf08483ac3246c15604d3009d9c49cf94c7c0d1a23b01ec5f835130c4':
                raise ValueError('ZIP must match the canonical package including metadata')
        with zipfile.ZipFile(archive) as z:
            if z.testzip() or any(z.read('EchemSpan/' + n) != files['dist/' + n] for n in PAIR):
                raise ValueError('ZIP integrity error')
        print('ZIP SHA256', hashlib.sha256(actual).hexdigest())
    print('Checked', len(entries), 'tracked files.')


def history(tip, deny):
    tip = git('rev-parse', '--verify', tip + '^{commit}').decode().strip()
    git('merge-base', '--is-ancestor', BASE, tip)
    seen = set()
    for rev in git('rev-list', tip, '^' + BASE).decode().splitlines():
        meta = git('show', '-s', '--format=%an <%ae>%n%cn <%ce>%n%B', rev)
        if inspect_bytes(meta, markers(deny)):
            raise ValueError('Check commit identity and message')
        check(rev, deny=deny, seen=seen)
    if tip == BASE:
        check(tip, deny=deny)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', default='HEAD')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--make', type=Path)
    parser.add_argument('--deny', type=Path)
    parser.add_argument('--binary', type=Path)
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--history')
    parser.add_argument('--push', action='store_true')
    opts = parser.parse_args()
    if opts.binary:
        issue = inspect_bytes(opts.binary.read_bytes(), markers(opts.deny), True)
        if issue:
            sys.exit(issue)
    elif opts.stage:
        for name in PAIR:
            issue = inspect_bytes((opts.stage / name).read_bytes(), markers(opts.deny), True)
            if issue:
                sys.exit(issue)
    elif opts.push:
        for row in sys.stdin:
            local, oid, remote, _ = row.split()
            if oid.strip('0'):
                if inspect_bytes(remote.encode(), markers(opts.deny)):
                    sys.exit('Check ref name')
                if git('cat-file', '-t', oid).strip() == b'tag':
                    if inspect_bytes(git('cat-file', 'tag', oid), markers(opts.deny)):
                        sys.exit('Check tag metadata')
                history(oid, opts.deny)
    elif opts.history:
        history(opts.history, opts.deny)
    else:
        check(opts.tree, opts.archive, opts.deny, opts.make)
