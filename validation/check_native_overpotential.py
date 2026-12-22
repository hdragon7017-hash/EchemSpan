"""Compare Tauri overpotential output to the established half-cell algorithm."""
from pathlib import Path
import json
import subprocess
import sys
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cycle_profiles import read_profiles
from symmetric_native import ENGINE

from long_cycle_ce import read_sample

def check(path,activation,diameter,first,last):
    opts={"diameter":diameter,"from":first,"to":last}
    if activation is not None: opts["activation"]=activation
    ref=read_profiles(path,diameter_mm=diameter,activation_count=activation,browse_start=first,browse_end=last)
    proc=subprocess.run([ENGINE,"--analyze","cycle_profiles",path,json.dumps(opts)],capture_output=True,check=True,timeout=90,creationflags=subprocess.CREATE_NO_WINDOW)
    output=json.loads(proc.stdout)
    rows=output["tables"][-1]["rows"]
    assert len(rows)==len(ref.overpotentials),(len(rows),len(ref.overpotentials))
    for row,expected in zip(rows,ref.overpotentials,strict=True):
        assert row[:3]==[("活化" if expected.activation else "正式"),expected.formal_cycle,expected.instrument_cycle]
        for actual,value in zip(row[3:8],(expected.plating_mv,expected.stripping_mv,expected.nucleation_mv,expected.dip_mv,expected.dip_capacity),strict=True):
            if value is None: assert actual is None,(row,expected)
            else: np.testing.assert_allclose(actual,value,rtol=1e-14,atol=1e-12)
        assert row[8]==expected.issue,(row,expected)
    print("passed",opts,len(rows),flush=True)

    return len(rows)

if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.is_dir():
        paths = sorted(path.glob("*.ndax"))
        assert paths, "No NDAX inputs"
        count = sum(check(p,read_sample(p).activation_count or 0,12,1,100000) for p in paths)
        print("Files",len(paths),"rows",count)
    else:
        for settings in [(None,12,1,100000),(0,14,2,30),(5,12,1,15)]:
            check(path,*settings)
