"""Round-trip a synthetic native Tafel workspace through classic v1.

Run: .venv/Scripts/python validation/check_legacy_save.py path/to/EchemSpan.exe [CHI_FILE]
Outputs use a temporary directory. An optional real CHI sample exercises the
automatic fit, classic reader, and hidden native workspace.
"""
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tafel_project import read_project
from tafel_analyzer import BatchAnalysisDialog, TafelMainWindow


def call(exe, *args, payload=None, ok=True):
    result = subprocess.run([str(exe), *map(str, args)], input=None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8'), capture_output=True)
    if ok and result.returncode:
        raise AssertionError(f'{args}: {result.stderr.decode("utf-8", "replace")}')
    if not ok and result.returncode == 0:
        raise AssertionError(f'{args}: malformed input was accepted')
    return result.stdout


def main(exe):
    with tempfile.TemporaryDirectory(prefix='echemspan-legacy-save-') as temp:
        tmp = Path(temp)
        source = tmp / 'sample.csv'
        points = [(i / 100, 0.00113 * 10 ** (1 + 5 * abs(i / 100))) for i in range(-10, 11)]
        source.write_text('Potential/V,Current/A\n' + ''.join(f'{x:.17g},{y:.17g}\n' for x, y in points), encoding='utf-8')
        opts = {'area': 1.13, 'auto': False, 'bounds': [-0.08, -0.03, 0.03, 0.08]}
        data = json.loads(call(exe, '--analyze', 'tafel', source, json.dumps(opts)))
        preview = json.loads(call(exe, '--analyze', 'tafel_preview', source, json.dumps(opts)))
        # Exercise known counts separately from an older native snapshot where
        # the parse counters were not retained.
        data['skipped'] = [2, 3, 4]
        preview.pop('skipped', None)
        meta = {'sample_name': '样品 α', 'experiment_date': '2026-01-01', 'test_conditions': '10 mA', 'reference_electrode': 'Ag/AgCl', 'notes': 'precision'}
        samples = [
            {'name': 'sample.csv', 'path': str(source), 'data': data, 'options': opts, 'metadata': meta, 'styles': {'0': {'x': [-0.1, 0.1]}}},
            {'name': 'pending.csv', 'path': str(tmp / 'pending.csv'), 'data': preview, 'options': {'area': 1.13, 'auto': True}, 'metadata': {}, 'styles': {'0': {'y': [-3, 5], 'font': 14, 'colors': {'0': '#123456'}}}, 'pending': {'status': '待计算', 'error': '', 'hasData': True}},
            {'name': 'failed.csv', 'path': str(tmp / 'failed.csv'), 'data': None, 'options': {'area': 1.13, 'auto': True}, 'metadata': {}, 'styles': {}, 'pending': {'status': '导入失败', 'error': 'missing', 'hasData': False}},
            {'name': 'fit-failed.csv', 'path': str(tmp / 'fit-failed.csv'), 'data': preview, 'options': opts, 'metadata': {}, 'styles': {}, 'pending': {'status': '拟合失败', 'error': '支路点不足', 'hasData': True}},
        ]
        trend = {'version': 1, 'baseline_key': None, 'settings': {'metric': 'density', 'semantic': 'exchange', 'mode': 'categorical', 'x_label': 'Condition', 'exclude_low_r_squared': False, 'r_squared_threshold': 0.95, 'log_y': False, 'descriptive_regression': False}, 'inputs': [{'id': f'S00{i+1}', 'label': f'label{i}', 'group': f'group{i}', 'include': i == 0, 'numeric_x': float(i)} for i in range(4)]}
        payload = {'active': 1, 'samples': samples, 'trend': trend}
        target = tmp / 'project.tafelproj'
        call(exe, '--legacy-save', target, payload=payload)
        before = target.read_bytes()
        call(exe, '--legacy-save', target, payload=payload, ok=False)
        assert target.read_bytes() == before
        source.unlink()  # Restore must use embedded measurements, not the source file.
        document = read_project(target)
        TafelMainWindow._decode_single_project_state(document['single'])
        restored = [BatchAnalysisDialog._project_row(row) for row in document['batch']['rows']]
        assert [row.status for row in restored] == ['成功', '待计算', '导入失败', '拟合失败']
        assert restored[3].error == '支路点不足'
        assert restored[0].metadata.as_dict() == meta
        assert restored[0].data.potentials_v.tolist() == [r[0] for r in data['tables'][0]['rows']]
        assert restored[0].data.currents_a.tolist() == [r[1] for r in data['tables'][0]['rows']]
        for row in (restored[1], restored[3]):
            assert row.data.potentials_v.tolist() == [r[0] for r in preview['tables'][0]['rows']]
            assert row.data.currents_a.tolist() == [r[1] for r in preview['tables'][0]['rows']]
        assert (restored[0].data.skipped_zero, restored[0].data.skipped_nonfinite, restored[0].data.skipped_malformed) == (2, 3, 4)
        assert document['echemspan_native']['samples'][0]['skipped_counts_known'] is True
        assert document['echemspan_native']['samples'][1]['skipped_counts_known'] is False
        assert document['echemspan_native']['skipped_counts_known'] is False
        for actual, expected in zip((restored[0].result.equilibrium_potential_v, restored[0].result.log_j0, restored[0].result.j0_ma_cm2), (m[1] for m in data['metrics'])):
            assert math.isclose(actual, expected, rel_tol=2e-10, abs_tol=1e-12)
        rows = document['batch']['trend_state']['inputs']
        assert [(r['label'], r['group'], r['numeric_x']) for r in rows] == [(f'label{i}', f'group{i}', float(i)) for i in range(4)]
        native = json.loads(call(exe, '--legacy-check', target))
        assert target.read_bytes() == before
        assert len(native['samples']) == 4 and native['snapshot']['rows'][0]['metadata'] == meta
        assert native['samples'][1]['pending']['status'] == '待计算' and not native['samples'][2]['pending']['hasData']
        assert native['samples'][3]['pending'] == samples[3]['pending']
        assert native['active'] == 1
        assert native['samples'][1]['options'] == samples[1]['options']
        assert native['samples'][1]['styles'] == samples[1]['styles']
        assert native['samples'][0]['skipped'] == [2, 3, 4]
        assert 'skipped' in native['samples'][1] and native['samples'][1]['skipped'] is None
        # Old native extensions and classic re-saves with stale extensions use
        # validated classic state; neither may apply mismatched native fields.
        for mutation in ('missing_binding', 'changed_row', 'damaged_style'):
            changed = json.loads(json.dumps(document, ensure_ascii=False))
            if mutation == 'missing_binding':
                changed['echemspan_native'].pop('binding')
            elif mutation == 'changed_row':
                changed['batch']['rows'][1]['error'] = 'edited in classic'
            else:
                changed['echemspan_native']['samples'][1]['styles']['0']['font'] = 999
            path = tmp / f'{mutation}.tafelproj'
            path.write_text(json.dumps(changed, ensure_ascii=False), encoding='utf-8')
            fallback = json.loads(call(exe, '--legacy-check', path))
            assert fallback['active'] == 0
            assert fallback['samples'][1]['options']['auto'] is False
            assert fallback['samples'][1]['pending']['status'] == '待计算'
            assert fallback['samples'][3]['pending'] == samples[3]['pending']
        bad = json.loads(json.dumps(payload, ensure_ascii=False))
        bad['samples'][0]['data']['metrics'][0][1] += 1
        call(exe, '--legacy-save', tmp / 'invalid.tafelproj', payload=bad, ok=False)
        assert not (tmp / 'invalid.tafelproj').exists()
        call(exe, '--legacy-save', target, payload=bad, ok=False)
        assert target.read_bytes() == before
        bad['samples'][0]['data']['metrics'][0][1] -= 1
        bad['samples'][0]['data']['skipped'] = [2, -1, 4]
        call(exe, '--legacy-save', tmp / 'invalid-count.tafelproj', payload=bad, ok=False)
        print('Classic Python and native legacy readers accepted the snapshot; fits, metadata, trend, pending states and precision match.')


def check_real(exe, source):
    original = source.read_bytes()
    options = {'area': 1.13, 'auto': True}
    styles = {'0': {'font': 14, 'grid': False, 'colors': {'0': '#0099aa'}}}
    data = json.loads(call(exe, '--analyze', 'tafel', source, json.dumps(options)))
    sample = dict(name=source.name, path=str(source), data=data, metadata={},
                  options=options, styles=styles)
    with tempfile.TemporaryDirectory(dir=ROOT / 'build', prefix='legacy-real-') as temp:
        project = Path(temp) / 'auto.tafelproj'
        call(exe, '--legacy-save', project, payload=dict(samples=[sample], active=0, trend=None))
        before = project.read_bytes()
        classic = BatchAnalysisDialog._project_row(read_project(project)['batch']['rows'][0])
        assert classic.status == '成功'
        rows = data['tables'][0]['rows']
        assert classic.data.potentials_v.tolist() == [r[0] for r in rows]
        assert classic.data.currents_a.tolist() == [r[1] for r in rows]
        fit = classic.result
        for value, metric in zip((fit.equilibrium_potential_v, fit.log_j0, fit.j0_ma_cm2),
                                 data['metrics'], strict=True):
            assert math.isclose(value, metric[1], rel_tol=2e-10, abs_tol=1e-12)
        native = json.loads(call(exe, '--legacy-check', project))['samples'][0]
        assert native['options'] == options and native['styles'] == styles
        view = json.loads(call(exe, '--workspace-probe', 'tafel', project))
        assert view['projectMatch'] and view['restored'] and view['tables'][0] == len(rows)
        assert view['metrics'] == data['metrics']
        assert source.read_bytes() == original and project.read_bytes() == before
        print('Real CHI round trip:', len(rows), 'points, E (V)', fit.equilibrium_potential_v,
              'j0 (mA/cm^2)', fit.j0_ma_cm2)


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        raise SystemExit('Usage: check_legacy_save.py <native executable> [CHI_FILE]')
    binary = Path(sys.argv[1]).resolve()
    main(binary)
    if len(sys.argv) == 3:
        check_real(binary, Path(sys.argv[2]).resolve())

