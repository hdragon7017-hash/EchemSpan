"""Audit a Git tree and optional Windows ZIP. Use a private denylist for local identifiers."""
import argparse
import io
import json
import sys
import hashlib
from pathlib import Path, PurePosixPath
import re
import struct
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args, **kwargs):
    return subprocess.check_output(['git', *args], cwd=ROOT, **kwargs)



BASE = '07efbc2ff7efebd1c34e063f0e9d395cf92424e0'
MANIFEST = 'validation/reviewed-assets.json'
PAIR = ('EchemSpan.exe', 'WebView2Loader.dll')
LEGAL = ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'DISCLAIMER.md', 'CITATION.cff')
# Only the exact public copyright lines in adler2, strsim and MinGW-w64.
# Any change, including an added address, restores the normal email check.
UPSTREAM_CREDITS = {
    'cee6a6bb0e7f88316d546588252daf826d56949cb844a6635e286fbaf6f60013',
    '467a7bfea294347410779482ac13be7116356cfbdbadfd996c1c4b2d40c282c8',
    'e07c242140bf93ad1b1d94f996837950e85b87a5b71aa01e552b5135cdf8da46',
}
HOOKS = {'.githooks/pre-commit', '.githooks/pre-push'}
TEXT = set('.cjs .cmd .css .gitignore .html .js .json .lock .md .ps1 .py .rs .spec .toml .yml'.split())
DOCS = set(LEGAL) | {'.gitattributes', 'requirements.txt', 'requirements-lock.txt', 'requirements-dev.txt', 'WindowsVersionInfo.txt'}
BIN = {'dist/' + n for n in PAIR} | {'prototype/bin/echemspan_compute.dll'}
# The original immutable trees still have two extra native files.
LEGACY_TREES = {BASE, '3add513b76805c9b41fe00f3ddfb68a0c1b72b22',
                'e4f5c344279296f941fa22b9e676c64ab17f0047'}
LEGACY_BIN = {'prototype/bin/EchemSpan-Symmetric.exe', 'prototype/bin/WebView2Loader.dll'}
PROFILE = re.compile(rb'(?i)(?:[a-z]:[/\\]+(?:users|documents and settings)[/\\]+|/(?:home|Users)/[\w.-]+/|BTS\d{2,}-\d+-\d+-\d+)')
EMBEDDED_DRIVE = re.compile(rb'(?i)(?<![a-z])[a-z]:[/\\](?!/)[\w.\x80-\xff -]+[/\\]')
DRIVE = re.compile(rb'(?i)(?<![a-z])[a-z]:[/\\](?!/)[\w.\x80-\xff -]+(?:[/\\]|\.[a-z0-9]{1,10}\b)')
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


# MinGW emits repeated 32-bit import addresses between DLL names. Removing
# every NUL can splice those addresses and library names into a fictitious
# email. Keep boundaries for this exact reviewed import sequence only. Scan
# the original bytes as well, and never exclude a file or an email address.
IMPORT_RUN = (b'dwmapi.dll\0\0' + (0x697140).to_bytes(4, 'little') * 13 +
              b'gdi32.dll\0\0\0' + (0x697154).to_bytes(4, 'little') * 3 +
              b'imm32.dll\0\0\0' + (0x697168).to_bytes(4, 'little') +
              b'msimg32.dll\0' + (0x69717c).to_bytes(4, 'little') * 3 + b'ole32.dll\0')


def separate_import_addresses(raw):
    """Keep DLL boundaries only where the PE descriptors prove their RVAs.

    MinGW relocates this exact import run whenever the image changes size.
    Never remove bytes, mask a DLL name or skip the original raw-byte scan.
    """
    try:
        pe, = struct.unpack_from('<I', raw, 60)
        magic, machine, count = struct.unpack_from('<4sHH', raw, pe)
        size, = struct.unpack_from('<H', raw, pe + 20)
        header = pe + 24
        if (magic != b'PE\0\0' or machine != 0x8664 or not 1 <= count <= 96
                or size < 128 or raw[header:header+2] != b'\x0b\x02'):
            return raw
        directory = struct.unpack_from('<II', raw, header + 120)
        for i in range(count):
            name, length, start, stored, pos = struct.unpack_from('<8sIIII', raw, header + size + i*40)
            if name.rstrip(b'\0') == b'.idata':
                break
        else:
            return raw
        if (directory != (start, length) or length > stored or pos + stored > len(raw)
                or pos < header + size + count*40):
            return raw
        data = raw[pos:pos+length]
        names = [b'dwmapi.dll\0\0', b'gdi32.dll\0\0\0', b'imm32.dll\0\0\0',
                 b'msimg32.dll\0', b'ole32.dll\0']
        offset = first = data.index(names[0])
        base = 15
        if struct.unpack_from('<I', data, 20*base+12)[0] != start+offset:
            # WinHTTP adds one import descriptor. The three preceding RVAs
            # now end in 0x40 and can join the DLL name into a false address.
            # Require both the new import and the complete adjacent record.
            http = struct.unpack_from('<I', data, 20*10+12)[0] - start
            if http < 0 or not data.startswith(b'WINHTTP.dll\0', http):
                return raw
            previous = b'api-ms-win-core-winrt-error-l1-1-0.dll\0\0'
            prefix = previous + struct.pack('<I', start+20*16)*3
            if (offset < len(prefix) or data[offset-len(prefix):offset] != prefix
                    or struct.unpack_from('<I', data, 20*15+12)[0] != start+offset-len(prefix)):
                return raw
            first -= 12
            base = 16
        for index, name in enumerate(names):
            desc = 20 * (base + index)
            if (struct.unpack_from('<I', data, desc+12)[0] != start+offset
                    or not data.startswith(name, offset)):
                return raw
            offset += len(name)
            if index < 4:
                addresses = struct.pack('<I', start+desc+20) * (13, 3, 1, 3)[index]
                if not data.startswith(addresses, offset):
                    return raw
                offset += len(addresses)
        run = data[first:offset]
        if any(MAIL.search(run[i:].decode('utf-16-le', 'replace').encode()) for i in (0, 1)):
            return raw
        return raw[:pos+first]+run.replace(b'\0', b' ')+raw[pos+offset:]
    except (struct.error, ValueError):
        return raw


def separate_runtime_addresses(raw):
    """Preserve NUL boundaries in a validated x64 PE exception table.

    Joining little-endian RVAs can manufacture an email across unrelated
    fields. All original bytes are scanned first. Fail closed if headers,
    function ranges, unwind references or table boundaries do not match.
    """
    try:
        pe, = struct.unpack_from('<I', raw, 60)
        signature, machine, count = struct.unpack_from('<4sHH', raw, pe)
        size, = struct.unpack_from('<H', raw, pe + 20)
        header = pe + 24
        if (signature != b'PE\0\0' or machine != 0x8664 or not 3 <= count <= 96 or
                size < 144 or raw[header:header+2] != b'\x0b\x02'):
            return raw
        directory = struct.unpack_from('<II', raw, header + 112 + 3*8)
        sections = {}
        for i in range(count):
            name, length, start, stored, pos = struct.unpack_from(
                '<8sIIII', raw, header + size + i*40)
            sections[name.rstrip(b'\0')] = start, length, stored, pos
        code, code_len, _, _ = sections[b'.text']
        unwind, unwind_len, _, _ = sections[b'.xdata']
        start, length, stored, pos = sections[b'.pdata']
    except (struct.error, KeyError):
        return raw
    if (directory != (start, length) or not length or length % 12 or
            pos < header + size + count*40 or length > stored or pos + stored > len(raw)):
        return raw
    table = raw[pos:pos+length]
    previous = code
    for begin, end, info in struct.iter_unpack('<III', table):
        if not (previous <= begin < end <= code + code_len and
                unwind <= info < unwind + unwind_len and info % 4 == 0):
            return raw
        previous = end
    # Retain the original scan if a real wide-string address occurs here.
    if any(MAIL.search(table[i:].decode('utf-16-le', 'replace').encode()) for i in (0, 1)):
        return raw
    return raw[:pos] + table.replace(b'\0', b' ') + raw[pos+length:]


def inspect_bytes(raw, private, binary=False, historical=False, fixture=False, notices=False):
    lower = raw.lower()
    if any(m in lower for m in private):
        return 'local identifier'
    for value in (raw, raw.replace(b'\0', b'')) if binary else (raw,):
        mail = MAIL.search(value)
        if mail and binary and value is not raw and raw.startswith(b'MZ'):
            separated = separate_import_addresses(separate_runtime_addresses(raw))
            separated = separated.replace(IMPORT_RUN, IMPORT_RUN.replace(b'\0', b' '))
            mail = MAIL.search(separated.replace(b'\0', b''))
        if mail and notices:
            mail = any(hashlib.sha256(line).hexdigest() not in UPSTREAM_CREDITS
                       for line in value.split(b'\n') if MAIL.search(line))
        if PROFILE.search(value) or mail:
            return 'profile, email or instrument identifier'
        if not historical and (EMBEDDED_DRIVE if binary else DRIVE).search(value):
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


def audit_file(name, raw, approved, private, historical=False):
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
    legacy_test = historical and name.startswith(('prototype/tests/', 'tests/', 'validation/check_'))
    return inspect_bytes(name.encode(), private) or inspect_bytes(raw, private, binary, legacy_test, fixture, name == "THIRD_PARTY_NOTICES.md")


def verify_distribution(files):
    expected = json.loads(files.get('validation/distribution.json', b'{}'))
    if set(expected) != set(PAIR):
        raise ValueError('Missing reviewed distribution digests')
    for name in PAIR:
        raw = files.get('dist/' + name, b'')
        if not raw.startswith(b'MZ') or hashlib.sha256(raw).hexdigest() != expected[name]:
            raise ValueError('Unreviewed distribution component: ' + name)


def package(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name in PAIR + LEGAL:
            data = entries['dist/' + name if name in PAIR else name]
            if not data.strip():
                raise ValueError('Empty release file: ' + name)
            info = zipfile.ZipInfo('EchemSpan/' + name)
            info.create_system = 0
            z.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=9)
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
    if tree == BASE and MANIFEST not in files:
        approved['design/EchemSpan.ico'] = approved['prototype/icons/icon.ico']
    if tree not in LEGACY_TREES:
        verify_distribution(files)
    if set(approved) != {n for n in files if reviewed(n)}:
        raise ValueError('Review the asset inventory')
    # Only these immutable pre-migration commits contain reviewed mock drive paths.
    historical = tree in {BASE, '3add513b76805c9b41fe00f3ddfb68a0c1b72b22'}
    for name, raw in files.items():
        key = (name, entries[name], approved.get(name), historical, tree in LEGACY_TREES)
        if seen is not None and key in seen:
            continue
        if tree in LEGACY_TREES and name in LEGACY_BIN:
            reason = inspect_bytes(raw, private, binary=True)
        else:
            reason = audit_file(name, raw, approved, private, historical)
        if seen is not None and not reason:
            seen.add(key)
        if reason:
            ref = hashlib.sha256(name.encode()).hexdigest()[:10]
            raise ValueError(f'{reason} (file ID {ref})')
    if make or archive:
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
        expected = json.loads((ROOT / 'validation/distribution.json').read_bytes())
        for name in PAIR:
            raw = (opts.stage / name).read_bytes()
            if name == 'WebView2Loader.dll' and hashlib.sha256(raw).hexdigest() != expected[name]:
                sys.exit('Unreviewed WebView2 loader. Refusing to start the staged application.')
            issue = inspect_bytes(raw, markers(opts.deny), True)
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
