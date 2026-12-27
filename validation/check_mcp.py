"""Exercise the installed stdio server with synthetic files and isolated grants."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile
import shutil
import subprocess
import tempfile

from synthetic_cells import generate, _write

ROOT = Path(__file__).resolve().parents[1]
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {}}


def check(exe, work):
    root = work / '合成 数据'
    root.mkdir()
    sources = generate(root / 'cells')
    target = work / 'output'
    target.mkdir()
    src = root / 'sample.txt'
    shutil.copyfile(ROOT / 'validation/batch-fixtures/group-a/sample.txt', src)
    outside = work / 'outside.txt'
    shutil.copyfile(src, outside)
    digest = hashlib.sha256(src.read_bytes()).digest()
    doc = work / 'EchemSpan/mcp-v1.json'
    doc.parent.mkdir()
    with subprocess.Popen([exe, '--mcp'], cwd=ROOT, env={**os.environ, 'LOCALAPPDATA': str(work)},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        def wire(data):
            server.stdin.write(data+b'\n')
            server.stdin.flush()
            return json.loads(server.stdout.readline())
        def rpc(method, **params):
            r = wire(json.dumps(dict(jsonrpc='2.0', id='req', method=method, params=params),
                                ensure_ascii=False).encode())
            assert r['id'] == 'req' and r['jsonrpc'] == '2.0', r
            return r
        def call(tool='analyze_data', fail=False, **kwargs):
            result = rpc('tools/call', name=tool, arguments=kwargs)['result']
            assert bool(result['isError']) == fail, result
            report = result['structuredContent']
            assert json.loads(result['content'][0]['text']) == report
            assert not {'plots', 'tables', 'raw', 'audit', 'revision'} & set().union(*(set(x) for x in report.get('items', [])))
            return report
        def config(enabled=True, **presets):
            doc.write_text(json.dumps(dict(enabled=enabled, roots=[str(root)], output=str(target),
                                           presets=presets)), encoding='utf8')
        assert wire(b'bad JSON')['error']['code'] == -32700
        assert wire(b'x' * (1024*1024+1))['error']['code'] == -32600
        discovery = rpc('server/discover', _meta=META)['result']
        assert discovery['resultType'] == 'complete'
        assert rpc('server/discover', _meta={**META, 'io.modelcontextprotocol/protocolVersion': 'future'})['error']['code'] == -32022
        catalog = rpc('tools/list', _meta=META)['result']
        for response in (discovery, catalog):
            assert type(response['ttlMs']) is int and response['ttlMs'] >= 0
            assert response['cacheScope'] == 'private'
        listing = catalog['tools']
        assert [t['name'] for t in listing] == ['inspect_data', 'analyze_data', 'export_origin', 'process_batch']
        assert rpc('initialize', protocolVersion='2025-11-25', capabilities={},
                   clientInfo={'name': 'test', 'version': '1'})['result']['serverInfo']['version'] == '0.2.1'
        server.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        assert rpc('ping')['result'] == {}
        assert rpc('tools/call', name='shell', arguments={})['error']['code'] == -32602
        call(path=str(src), fail=True)
        config()
        assert call('inspect_data', path=str(src))['items'][0]['required'] == ['area']
        assert call('export_origin', path=str(src))['status'] == 'needs_input'
        for args in [dict(path=str(outside)), dict(path=str(root / '..' / outside.name)),
                     dict(path=str(src)+':other'), dict(path='relative.txt'),
                     dict(path=str(src), options={'area': -1}), dict(path=str(src), options={'_audit': True}),
                     dict(path=str(src), target=str(outside)), dict(path=str(src), paths=[str(src)])]:
            assert call(fail=True, **args)['status'] == 'error'
        config(area=1.13)
        assert call(path=str(src))['items'][0]['options']['area'] == 1.13
        assert call(path=str(src), options={'area': 2})['items'][0]['options']['area'] == 2
        assert call(paths=[str(src), str(src)])['items'][0]['metrics']
        assert len(call(paths=[str(src), str(src)])['items']) == 1
        assert call(path=str(sources['half']))['items'][0]['required'] == ['method']
        assert call(path=str(sources['ace']))['items'][0]['route'] == 'aurbach'
        assert call(path=str(sources['full_cycling']), method='full_cycling')['items'][0]['required'] == ['mass']
        assert call(path=str(sources['half']), method='cycle_profiles')['items'][0]['required'] == ['diameter']
        batch = root / '对称电池'
        batch.mkdir()
        for label in ['B', 'A']:
            shutil.copyfile(sources['symmetric'], batch / (label+'.ndax'))
        data = call(path=str(batch))
        assert [s['file'] for s in data['items']] == ['A.ndax', 'B.ndax'], data
        assert all(s['route'] == 'symmetric_cycle' and s['metrics'] for s in data['items']), data
        duplicate = root / 'duplicate'
        duplicate.mkdir()
        shutil.copyfile(src, duplicate / src.name)
        pair = call(paths=[str(src), str(duplicate / src.name)])['items']
        assert pair[0]['file'] == pair[1]['file'] and pair[0]['source'] != pair[1]['source']
        conflicting = batch / 'full-voltages.ndax'
        shutil.copyfile(sources['full_cycling'], conflicting)
        assert call('process_batch', path=str(conflicting))['status'] == 'needs_input'
        mixed = call('process_batch', paths=[str(src), str(sources['half'])])
        assert mixed['status'] == 'needs_input' and not mixed['outputs']
        summary = root / 'summary.csv'
        summary.write_text('Cycle,CE (%)\n1,98\n2,97\n3,96\n', encoding='utf8')
        assert call(path=str(summary))['items'][0]['required'] == ['activation']
        assert call(path=str(summary), options={'activation': 0})['items'][0]['metrics']
        config(False)
        call(path=str(src), fail=True)
        assert not list(target.iterdir())
        assert hashlib.sha256(src.read_bytes()).digest() == digest

        # Switch a running server without granting any permanent input/output directory.
        def direct(enabled=True, **presets):
            doc.write_text(json.dumps(dict(enabled=enabled, direct_paths=True,
                roots=[], output=None, presets=presets)), encoding='utf8')
        direct()
        assert call(path=str(outside))['items'][0]['required'] == ['area']
        for p in [Path(work.anchor), work / '..' / work.name, str(outside)+':other',
                  r'\\server\share\sample.txt', 'relative.txt', work / 'missing.txt']:
            assert call(path=str(p), fail=True)['status'] == 'error'
        assert call(path=str(src), output=str(target), fail=True)['status'] == 'error'
        direct_folder = work / '按路径读取'
        direct_folder.mkdir()
        recorded = direct_folder / '样品 A.txt'
        recorded.write_bytes(b'Electrode area (cm2) = 1.13\n' + src.read_bytes())
        before = recorded.read_bytes()
        other = direct_folder / 'not-an-input.ndax'
        other.write_bytes(b'invalid')
        analysis = call(path=str(recorded))
        assert len(analysis['items']) == 1
        item = analysis['items'][0]
        assert item['options']['area'] == 1.13 and abs(item['metrics'][2][1]-0.7293781070910782) < 1e-12
        assert item['source'] == {'root': 1, 'relative': recorded.name}
        assert not (direct_folder/'EchemSpan导出').exists()
        assert call('process_batch', path=str(direct_folder), fail=True)['status'] == 'error'
        assert not (direct_folder/'EchemSpan导出').exists()
        other.unlink()
        # The instrument record and a single loop identify mass and zero formation.
        full = work / 'full_cycling.ndax'
        with ZipFile(sources['full_cycling']) as z, ZipFile(full, 'w') as dest:
            for member in z.namelist():
                contents = z.read(member)
                if member == 'Step.xml':
                    contents = contents.replace(b'<config>', b'<config><Head_Info><SCQ Value="10000"/></Head_Info>')
                dest.writestr(member, contents)
        direct(area=3.0, mass=5.0, formation=2)
        result = call(path=str(full))['items'][0]
        assert result['route'] == 'full_cycling' and result['params']['mass'] == 10.0
        assert result['params']['formation'] == 0
        picked = call(path=str(full), options={'cycles': [1, 30]})['items'][0]
        assert picked['params']['cycles'] == [1] and picked['params']['omitted'] == [30]
        assert picked['params']['profileRanges'] == [[1, 2]] and picked['metrics'] == result['metrics']
        assert call(path=str(full), options={'mass': 8, 'formation': 1})['items'][0]['params']['mass'] == 8
        assert call('inspect_data',path=str(recorded))['items'][0]['options']['area'] == 1.13
        assert call(path=str(recorded),options={'area': 2})['items'][0]['options']['area'] == 2
        assert call(path=str(src))['items'][0]['options']['area'] == 3
        conflict = direct_folder / 'conflict.txt'
        for bad in (b'1 2', b'1^2'):
            conflict.write_bytes(b'Area (cm2) = ' + bad + b'\n' + src.read_bytes())
            result = call('analyze_data', path=str(conflict))
            assert result['status'] == 'needs_input' and result['items'][0]['required'] == ['area']
        conflict.write_bytes(b'Area (cm2) = 2.0\n' + before)
        assert call('export_origin', path=str(direct_folder))['status'] == 'needs_input'
        assert not (direct_folder/'EchemSpan导出').exists()
        conflict.unlink()
        direct()
        other_dir = work / '另一个目录'
        other_dir.mkdir()
        same_name = other_dir / recorded.name
        shutil.copyfile(recorded, same_name)
        pair = call(paths=[str(recorded),str(same_name),str(recorded)])['items']
        assert len(pair) == 2 and [i['source']['root'] for i in pair] == [1,2]
        for name in ['说明.txt', 'notes.csv', '~$bad.xlsx', 'skip.esproj', 'skip.md', '.hidden.ndax']:
            (direct_folder/name).write_text('not measurement data', encoding='utf8')
        for name in ['EchemSpan导出', '.cache']:
            sub = direct_folder/name
            sub.mkdir()
            (sub/'bad.ndax').write_bytes(b'not measurement data')
        batch_report = call(path=str(direct_folder))
        assert len(batch_report['items']) == 1 and batch_report['ignored'] == 8, batch_report
        assert call(path=str(direct_folder/'说明.txt'),fail=True)['status'] == 'error'
        # Without a cell name, allow balanced timed reversals only with matching plateaus.
        unnamed = other_dir / 'A.ndax'
        protocol = [(2,2,3600,None,None,None),(3,1,3600,None,None,None),(4,5,0,None,2,3)]
        records = []
        for cycle in range(1,4):
            records += [(2,2,cycle,3600,1.,0.2,-0.1),(3,1,cycle,3600,0.9,0.04,0.06)]
        _write(unnamed, protocol, records)
        assert call(path=str(unnamed))['items'][0]['route'] == 'symmetric_cycle'
        assert call(path=str(sources['half']))['items'][0]['required'] == ['method']
        # The service must not follow a redirected input or output folder.
        redirect = other_dir / 'EchemSpan导出'
        try:
            redirect.symlink_to(target, target_is_directory=True)
        except OSError:
            import _winapi
            _winapi.CreateJunction(str(target),str(redirect))
        try:
            assert call(path=str(redirect), fail=True)['status'] == 'error'
            assert call('export_origin', path=str(same_name), fail=True)['status'] == 'error'
            assert not list(target.iterdir())
        finally:
            redirect.rmdir()
        assert recorded.read_bytes() == before and same_name.read_bytes() == before
        direct(False)
        call(path=str(recorded), fail=True)
        config()
        call(path=str(recorded), fail=True)
        assert not list(target.iterdir())
        server.stdin.close()
        assert server.wait(timeout=10) == 0
        assert not server.stdout.read()
    print('PASS: MCP stdio, restricted and direct paths, file metadata, batch selection, link rejection, revocation and input preservation')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT/'build', prefix='mcp-protocol-') as directory:
        check(args.exe.resolve(strict=True), Path(directory))
