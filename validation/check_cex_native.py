"""Compare native CEX record decoding against LAND Python for local files."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from land_cex import read_cex_steps, CexError
import cycling_native
# Force independent Python cycle selection/calculation even if a native DLL is present.
cycling_native.bind = lambda *args, **kwargs: None

max_error = 0.0
_original_allclose = np.testing.assert_allclose

def compare(actual, expected, **kwargs):
    global max_error
    a, b = np.broadcast_arrays(np.asarray(actual, dtype=float), np.asarray(expected, dtype=float))
    finite = np.isfinite(a) & np.isfinite(b)
    if finite.any():
        max_error = max(max_error, float(np.max(np.abs(a[finite] - b[finite]))))
    _original_allclose(actual, expected, **kwargs)

def rejected(proc, path, route):
    assert proc.returncode == 1 and proc.stderr.strip(), (path, route, proc.returncode, proc.stderr)



def check(exe, paths):
    good=rejected=0
    for path in paths:
        p=subprocess.run([exe,"--cex",str(path)],capture_output=True,timeout=120)
        try:
            reference=read_cex_steps(path)
        except CexError:
            assert p.returncode != 0,(path,p.stdout[:200])
            rejected+=1
            continue
        assert p.returncode==0,(path,p.stderr.decode(errors="replace"))
        actual=json.loads(p.stdout)
        assert len(actual)==len(reference),path
        for a,b in zip(actual,reference,strict=True):
            for key in ("number","program_step","cycle_marker","plating"):
                assert a[key]==getattr(b,key),(path,key,a[key],getattr(b,key))
            for key in ("current_ma","duration_s","capacity_mah","voltage_v"):
                compare(a[key],getattr(b,key),rtol=1e-14,atol=1e-12,equal_nan=True,err_msg=str(path)+" "+key)
            issue={"":"","empty":"工步缺少采样记录","invalid":"工步记录回退或与量程、方向不一致","unfinished":"末工步未记录结束"}[a["issue"]]
            assert b.issue==issue,(path,a["number"],a["issue"],b.issue)
        good+=1
        print("OK",path,len(actual),flush=True)
    print(f"CEX comparison passed {good}, both rejected {rejected}")
    assert good


def analyses(exe,paths):
    from long_cycle_ce import _read_land_cex, formal_cycles, CEError
    from cycle_profiles import read_profiles
    count=rejected_count=0
    options={"activation":0,"diameter":12,"from":1,"to":3}
    for path in paths:
        try:
            sample=_read_land_cex(path)
        except CEError:
            for route in ("long_ce", "cycle_profiles"):
                proc=subprocess.run([exe,"--analyze",route,str(path),json.dumps(options)],capture_output=True,timeout=90)
                rejected(proc,path,route)
            rejected_count+=1
            print("HALF BOTH REJECTED",path,flush=True)
            continue
        def run(route):
            result=subprocess.run([exe,"--analyze",route,str(path),json.dumps(options)],capture_output=True,check=True,timeout=90)
            return json.loads(result.stdout)
        result=run("long_ce")
        auto=subprocess.run([exe,"--analyze","long_ce",str(path),"{}"],capture_output=True,timeout=90)
        if sample.activation_count is None:
            rejected(auto,path,"long_ce auto")
        else:
            assert auto.returncode == 0,(path,auto.stderr)
            assert json.loads(auto.stdout)["params"]["activation"]==sample.activation_count,path
        formal=formal_cycles(sample,0)
        rows=result["tables"][0]["rows"]
        assert len(rows)==len(formal),path
        for row,(number,cycle) in zip(rows,formal,strict=True):
            assert row[:4]==[number,cycle.instrument_cycle,cycle.deposition_step,cycle.stripping_step],path
            for actual,expected in zip(row[4:7],(cycle.deposition_mah,cycle.stripping_mah,cycle.ce_percent),strict=True):
                if expected is None: assert actual is None,path
                else: compare(actual,expected,rtol=1e-14,atol=1e-12,err_msg=str(path))
        reference=read_profiles(path,diameter_mm=12,activation_count=0,browse_start=1,browse_end=3)
        result=run("cycle_profiles")
        rows=result["tables"][-1]["rows"]
        assert len(rows)==len(reference.overpotentials),path
        for row,expected in zip(rows,reference.overpotentials,strict=True):
            assert row[:3]==[("活化" if expected.activation else "正式"),expected.formal_cycle,expected.instrument_cycle],path
            for actual,value in zip(row[3:8],(expected.plating_mv,expected.stripping_mv,expected.nucleation_mv,expected.dip_mv,expected.dip_capacity),strict=True):
                if value is None: assert actual is None,path
                else: compare(actual,value,rtol=1e-14,atol=1e-12,err_msg=str(path))
            assert row[8]==expected.issue,path
        expected_branches = {(curve.cycle_number, color): branch
                             for curve in reference.curves
                             for color, branch in (("#27658b", curve.stripping), ("#c46646", curve.plating))}
        assert result["params"].get("omitted",[]) == list(reference.unavailable_cycles), path
        # Native workspaces require a drawable pair. Selecting only an
        # unavailable cycle must give a clear error, never a spurious curve.
        for number in reference.unavailable_cycles:
            one = dict(options, **{"from": int(number), "to": int(number)})
            proc = subprocess.run([exe, "--analyze", "cycle_profiles", str(path), json.dumps(one)],
                                  capture_output=True, timeout=90)
            rejected(proc, path, "unavailable cycle")
            assert b"No paired curves" in proc.stderr, (path, number, proc.stderr)
        series_list=result["plots"][0]["series"]
        actual_branches={(series["cycle"],series["color"]):series for series in series_list}
        assert len(actual_branches)==len(series_list) and actual_branches.keys()==expected_branches.keys(), (path,actual_branches.keys(),expected_branches.keys())
        for key,branch in expected_branches.items():
            series=actual_branches[key]
            compare(series["x"],branch.areal_capacity(reference.area_cm2),rtol=1e-14,atol=1e-12,err_msg=str(path))
            compare(series["y"],branch.voltage_v,rtol=0,atol=0,err_msg=str(path))
        count+=1
    assert count
    print(f"CEX long cycling and profiles verified on {count} files; both routes rejected {rejected_count}")

def symmetric(exe,paths):
    from symmetric_cycling import read_symmetric
    checked=0
    for path in paths:
        if "对称" not in str(path): continue
        try: ref=read_symmetric(path)
        except Exception: continue
        for route in ("symmetric_cycle","symmetric_rate"):
            p=subprocess.run([exe,"--analyze",route,str(path),"{}"],capture_output=True,check=True,timeout=100)
            doc=json.loads(p.stdout)
            plot=doc["plots"][0]["series"][0]
            compare(plot["x"],ref.time_h,rtol=1e-14,atol=1e-12,err_msg=str(path))
            compare(plot["y"],ref.voltage_mv,rtol=1e-14,atol=1e-12,err_msg=str(path))
            rows=doc["tables"][0]["rows"]
            assert len(rows)==len(ref.polarization),(path,len(rows),len(ref.polarization))
            for row,c in zip(rows,ref.polarization,strict=True):
                for a,b in zip(row,(c.number,c.stage,c.time_h,c.current_ma,c.first_mv,c.reverse_mv,c.polarization_mv),strict=True):
                    if b is None: assert a is None,(path,row,c)
                    else: compare(a,b,rtol=1e-14,atol=1e-12,err_msg=str(path))
            assert doc["metrics"][2][1]==ref.skipped_cycles,path
        checked+=1
    assert checked
    print(f"CEX symmetric traces and polarization verified on {checked} files")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("exe",type=Path)
    parser.add_argument("directory",type=Path)
    args=parser.parse_args()
    paths=list(args.directory.rglob("*.cex"))
    check(args.exe,paths)
    analyses(args.exe,paths)
    symmetric(args.exe,paths)
    print(f"Maximum absolute error among finite allclose comparisons: {max_error:.17g}")

