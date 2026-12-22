"""Compare native trend calculations with the existing Python model.

Usage: .venv/Scripts/python.exe validation/check_trend_native.py PATH_TO_EXE
"""
import dataclasses
import json
import math
import os
from pathlib import Path
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import i18n
from tafel_trend import TrendInput, TrendRecord, TrendSettings, TrendError, analyse_trend, comparisons

exe = str(Path(sys.argv[1]).resolve())
max_abs = 0.0
max_rel = 0.0
worst = None
checks = 0
passed = rejected = 0


def _call(req):
    args = [exe] if Path(exe).name in ("trend-test.exe", "trend_test.exe") else [exe, "--trend"]
    p = subprocess.run(args, input=json.dumps(req, ensure_ascii=False).encode("utf-8"), capture_output=True)
    if p.returncode:
        assert p.returncode == 1 and not p.stdout, ("Unexpected exit or partial JSON", p.returncode, p.stdout[:200], p.stderr[:200])
        return None, p.stderr.decode("utf-8", errors="replace").strip()
    result = json.loads(p.stdout.decode("utf-8"))
    if isinstance(result, dict) and "error" in result:
        return None, str(result["error"])
    return result, None


def call(req):
    global passed, rejected
    result, error = _call(req)
    if error is None:
        passed += 1
    else:
        rejected += 1
    return result, error


def compare(a, b, path="root"):
    global max_abs, max_rel, checks, worst
    if isinstance(b, dict):
        assert isinstance(a, dict) and set(a) == set(b), (path, a, b)
        for k in b: compare(a[k], b[k], path + "." + k)
    elif isinstance(b, (list, tuple)):
        assert isinstance(a, list) and len(a) == len(b), (path, a, b)
        for i, (x, y) in enumerate(zip(a, b)): compare(x, y, f"{path}[{i}]")
    elif isinstance(b, float):
        assert isinstance(a, (float, int)), (path, a, b)
        delta=abs(a-b); rel=delta/max(abs(b), 1e-300)
        if rel > max_rel:
            worst = (path, a, b, delta)
        max_abs=max(max_abs,delta); max_rel=max(max_rel,rel); checks += 1
        assert math.isclose(a,b,rel_tol=2e-12,abs_tol=2e-12), (path,a,b)
    else:
        assert a == b, (path,a,b)


def record(i, density, reason="", r2=.99):
    return TrendRecord(str(i),f"synthetic/data/{i}.txt",f"sample{i}","成功",reason,1.13,(-.2,-.1),(.1,.2),density,math.log10(density),.01*i,-10.,20.,r2,r2)


def run(items, settings, baseline=False):
    analysis=analyse_trend(items,settings)
    key=baseline if isinstance(baseline, str) else analysis.summaries[0].key if baseline else None
    expected=dataclasses.asdict(analysis)
    expected["comparisons"]=comparisons(analysis,key)
    request={"inputs":[dataclasses.asdict(x) for x in items],"settings":dataclasses.asdict(settings),"baseline_key":key,"en":False}
    actual,err=call(request)
    assert err is None, err
    compare(actual,expected)
    return request


items=[TrendInput(record(i,d),group="series" if i < 7 else "control", numeric_x=float((i-1)//2)) for i,d in enumerate([2,4,6,.2,.4,.6,1],1)]
items += [TrendInput(record(8,1,"拟合失败"),include=False,group="bad"), TrendInput(record(9,1,r2=.8),group="weak",numeric_x=1)]
for metric in ("density","log_density","potential","beta_anodic","beta_cathodic"):
    for semantic in ("exchange","corrosion"):
        for mode in ("categorical","numeric"):
            req=run(items,TrendSettings(metric=metric,semantic=semantic,mode=mode,exclude_low_r_squared=True,descriptive_regression=True),True)
# Different precision and magnitude exercise stable keys and numeric grouping.
for x in [1e-8,1e-4,1e15,1.234567890123456,-0.0,-1e-7]:
    run([TrendInput(record(1,2),group="x",numeric_x=x)],TrendSettings(mode="numeric"))
# Unicode casefold ordering, including expansions and Greek final sigma.
run([TrendInput(record(i,1+i),group=group) for i,group in enumerate(
    ["ß", "sz", "ss", "Σ", "ς", "σ", "İ", "i", "中", "ẞ", "ﬃ", "ffi", "Ꭰ", "ꭰ", "ᏸ", "Ᏸ"],1)], TrendSettings())
# Failure conditions and invalid reference.
for req in [dict(req, baseline_key="missing"), {"inputs":[],"settings":{}}, {"inputs":[dataclasses.asdict(items[0])],"settings":{"r_squared_threshold":1.1}}]:
    result,err=call(req)
    assert err, (result,err)
    try:
        py_inputs=[TrendInput(TrendRecord(**row["record"]), **{k:v for k,v in row.items() if k != "record"}) for row in req["inputs"]]
        expected=analyse_trend(py_inputs,TrendSettings(**req["settings"]))
        comparisons(expected, req.get("baseline_key"))
        raise AssertionError("Python unexpectedly accepted invalid request")
    except TrendError as exc:
        assert str(exc) == err, (str(exc),err)
# English quality diagnostics and explicit user / X exclusions.
i18n._language = "en"
extra=[TrendInput(record(1,2),group=" "), TrendInput(record(2,3),group="num"),
       TrendInput(record(3,4,r2=.8),group="num",numeric_x=2),
       TrendInput(record(4,5),group="num",numeric_x=3),
       TrendInput(record(5,6),include=False,group="num",numeric_x=4)]
settings=TrendSettings(mode="numeric",exclude_low_r_squared=True)
a=analyse_trend(extra,settings)
req={"inputs":[dataclasses.asdict(x) for x in extra],"settings":dataclasses.asdict(settings),"en":True}
expected=dataclasses.asdict(a); expected["comparisons"]=comparisons(a,None)
actual,err=call(req); assert err is None,err
compare(actual,expected)
# Case-sensitive groups, whitespace normalization, and Chinese reference keys.
i18n._language = "zh_CN"
mixed=[TrendInput(record(1,2),group=" 对照组 ",numeric_x=-0.0),
       TrendInput(record(2,4),group="对照组",numeric_x=0.0),
       TrendInput(record(3,8),group="A",numeric_x=1.0),
       TrendInput(record(4,6),group="a",numeric_x=1.0)]
run(mixed,TrendSettings(mode="numeric",semantic="corrosion"),"对照组|-0|1")

# Equal Unicode casefold keys interleave series by X but must remain separate.
interleaved=[TrendInput(record(i+1,2+i),group=group,numeric_x=x)
             for i,(group,x) in enumerate([(g,x) for x in (0.0,1.0,2.0) for g in ("ss","ß")])]
run(interleaved,TrendSettings(mode="numeric",descriptive_regression=True))

# Reject rather than emitting JSON null or aborting on intermediate overflow.
def request_for(items, **kwargs):
    return {"inputs":[dataclasses.asdict(item) for item in items], **kwargs}
large=[TrendInput(record(1,1e308),group="a"), TrendInput(record(2,1e308),group="a")]
contrast=[TrendInput(record(1,1e-308),group="a"), TrendInput(record(2,1e308),group="b")]
extreme_x=[TrendInput(record(i,1+i),group="a",numeric_x=x) for i,x in enumerate([-1e308,0.0,1e308],1)]
spread=[TrendInput(record(1,1e200),group="a"),TrendInput(record(2,2e200),group="a")]
small_x=[TrendInput(record(i,1+i),group="a",numeric_x=x) for i,x in enumerate([0.0,1e-200,2e-200],1)]
for bad in [request_for(large), request_for(spread), request_for(contrast,baseline_key="a||1"),
            request_for(small_x,settings={"mode":"numeric","descriptive_regression":True}),
            request_for(extreme_x,settings={"mode":"numeric","descriptive_regression":True}),
            {"inputs":[None]}, {"inputs":[{"record":None}]},
            {"inputs":[dataclasses.asdict(items[0])],"settings":{"r_squared_threshold":None}}]:
    result,err=call(bad)
    assert result is None and err, (result,err)

# Distinct groups preserve first-seen key numbering even after sorting.
many=[TrendInput(record(i,1.0),group=f"组{4096-i:04d}",numeric_x=float(i)) for i in range(4096)]
actual,err=call(request_for(many,settings={"mode":"numeric","descriptive_regression":True}))
assert err is None, err
assert len(actual["summaries"])==4096 and not actual["regressions"]
assert actual["summaries"][0]["key"] == "组0001|4095|4096"
assert actual["summaries"][-1]["key"] == "组4096|0|1"
print(f"Trend parity passed: {passed} successful cases, {rejected} failure cases, {checks} floating comparisons; max absolute {max_abs:.3g}, max relative {max_rel:.3g}")
print("Largest relative difference (field, native, reference, absolute):", worst)
