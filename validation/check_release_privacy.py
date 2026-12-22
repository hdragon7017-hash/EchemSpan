"""Audit a Git tree and optional Windows ZIP. Use a private denylist for local identifiers."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args, **kwargs):
    return subprocess.check_output(['git', *args], cwd=ROOT, **kwargs)


def check(tree, archive=None, deny=None):
    # Read only tracked bytes, never the surrounding experiment directories.
    entries = {}
    for row in git('ls-tree', '-rz', tree).split(b'\0'):
        if row:
            fields, name = row.split(b'\t', 1)
            entries[name.decode()] = fields.split()[-1]
    blobs = iter(dict.fromkeys(entries.values()))
    ids = list(blobs)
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
    terms = [str(ROOT), str(Path.home())]
    if deny:
        terms.extend(s.strip() for s in deny.read_text('utf-8-sig').splitlines() if s.strip())
    markers = [s.encode(enc).lower() for s in terms for enc in ('utf8', 'utf-16-le')]
    bad = []
    for name, oid in entries.items():
        raw = content[oid]
        path = PurePosixPath(name)
        ext = path.suffix.lower()
        if ext in {'.ndax', '.cex', '.esproj', '.tafelproj', '.xls', '.xlsx', '.zip', '.ndc'}:
            bad.append((name, 'experiment or archive'))
        if ext == '.opju' and name != 'templates/TafelOrigin.opju':
            bad.append((name, 'unreviewed project'))
        if ext in {'.csv', '.txt'} and not (name.startswith('requirements') or name == 'WindowsVersionInfo.txt'):
            if not raw.lower().startswith(b'synthetic'):
                bad.append((name, 'unmarked fixture'))
        if ext == '.png' and name.startswith('design/') and name != 'design/EchemSpanLogo.png':
            i = 8
            while i < len(raw):
                if raw[i+4:i+8] not in (b'IHDR', b'IDAT', b'IEND'):
                    bad.append((name, 'unexpected PNG metadata'))
                    break
                i += 12 + int.from_bytes(raw[i:i+4], 'big')
        payload = name.encode() + b'\0' + raw
        lower = payload.lower()
        if any(m in lower for m in markers):
            bad.append((name, 'private marker'))
        if re.search(rb'(?i)(?:[a-z]:[/\\](?:users|documents and settings)[/\\]|/home/[a-z0-9._-]+/|BTS\d{2,}-\d+-\d+-\d+)', payload):
            bad.append((name, 'profile path or instrument identifier'))
        if ext in {'.exe', '.dll'} and re.search(rb'(?i)[a-z]:[/\\][a-z0-9_. -]{2,}[/\\]', raw):
            bad.append((name, 'embedded build path'))
    if archive:
        with zipfile.ZipFile(archive) as z:
            expected = ['EchemSpan/EchemSpan.exe', 'EchemSpan/WebView2Loader.dll']
            if sorted(z.namelist()) != expected or z.comment or z.testzip():
                raise ValueError('Unexpected ZIP contents')
            for member in expected:
                if z.read(member) != content[entries['dist/' + member.split('/')[-1]]]:
                    raise ValueError('Release binary differs from Git tree')
                if z.getinfo(member).comment or z.getinfo(member).extra:
                    raise ValueError('Unexpected ZIP metadata')
        print('ZIP SHA256', hashlib.sha256(archive.read_bytes()).hexdigest())
    if bad:
        raise SystemExit(str(bad))
    print('Checked', len(entries), 'tracked files. Review images and proprietary templates separately.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', default='HEAD')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--deny', type=Path, help='Local UTF-8 file of private strings, one per line')
    opts = parser.parse_args()
    check(opts.tree, opts.archive, opts.deny)
