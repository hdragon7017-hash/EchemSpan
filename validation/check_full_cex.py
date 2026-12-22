"""Validate LAND full-cell profiles and every formal cycle using classic data."""
import json
import math
from pathlib import Path
import subprocess
import sys
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from full_cell import read_full_cell, formal_full_cycles
from land_cex import read_cex_steps

def check(exe,folder):
    count=rows=0
    for path in folder.rglob('*.cex'):
        if not any(name in str(path) for name in ['全电池','无负极']): continue
        try:
            source=read_full_cell(path)
        except ValueError:
            assert subprocess.run([exe,'--analyze','full_cycling',path,'{}'],capture_output=True).returncode
            continue
        steps=read_cex_steps(path)
        for route in ['full_cycling','full_rate']:
            params={'formation':0,'mass':3.75}
            result=subprocess.run([exe,'--analyze',route,path,json.dumps(params)],capture_output=True,timeout=60)
            assert not result.returncode,(path,result.stderr)
            data=json.loads(result.stdout)
            formal=dict(formal_full_cycles(source,0))
            for row,(n,c) in zip(data['tables'][0]['rows'],formal.items(),strict=True):
                spec=None if c.discharge_mah is None else c.discharge_mah*1000/params['mass']
                for x,y in zip(row,[n,c.instrument_cycle,c.charge_mah,c.discharge_mah,spec,c.efficiency,c.current_ma,c.program_step],strict=True):
                    assert x==y or (x is not None and y is not None and math.isclose(x,y,rel_tol=1e-14,abs_tol=1e-12)),(path,x,y)
                rows+=1
            for i,n in enumerate(data['params']['cycles']):
                c=formal[n]
                for j,num in enumerate([c.charge_step,c.discharge_step]):
                    step=steps[num-1]
                    series=data['plots'][1]['series'][2*i+j]
                    np.testing.assert_array_equal(series['y'],step.voltage_v)
                    np.testing.assert_allclose(series['x'],(step.capacity_mah-step.capacity_mah[0])*(1000/params['mass']),rtol=1e-14,atol=1e-12)
        count+=1
    assert count
    print('Full CEX files',count,'rows across cycling and rate',rows)
if __name__=='__main__':check(Path(sys.argv[1]),Path(sys.argv[2]))
