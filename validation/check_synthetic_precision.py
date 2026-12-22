"""Reproduce the synthetic precision report with the distributed Windows executable."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import check_native_workspaces as ref
import compute_native
from synthetic_cells import generate
from half_cell_overpotential import measure_overpotential

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXE = ROOT / "dist" / "EchemSpan.exe"


def tafel():
    cases = json.loads((HERE / "batch-expected.json").read_text("utf8"))
    assert len(cases) == 2
    for case in cases:
        path = HERE / "batch-fixtures" / case["sample"]
        area = case["area"]
        data = ref.tafel.load_chi_file(path)
        automatic = ref.tafel.automatic_tafel_ranges(data, area)
        for auto in (True, False):
            bounds = automatic if auto else ((-.12, -.03), (.03, .12))
            fit = ref.tafel.analyse_tafel(data, area, *bounds)
            out = ref.native("tafel", path, auto=auto, area=area, bounds=sum(bounds, ()))
            assert out["params"]["bounds"] == list(sum(bounds, ()))
            rows = np.asarray(out["tables"][0]["rows"])
            assert len(rows) == 1001
            np.testing.assert_array_equal(rows[:, 0], data.potentials_v)
            np.testing.assert_array_equal(rows[:, 1], data.currents_a)
            log_delta = np.max(abs(rows[:, 2] - fit.log_current_density))
            assert log_delta <= 1e-14
            result = [m[1] for m in out["metrics"]]
            py = [fit.equilibrium_potential_v, fit.log_j0, fit.j0_ma_cm2]
            theory = [case[k] for k in ("Eeq", "log_j0", "j0")]
            for label, branch, row in zip(("cathodic", "anodic"), (fit.cathodic, fit.anodic),
                                          out["tables"][1]["rows"], strict=True):
                assert branch.count == row[4] == (76 if auto else 91)
                result.extend(row[1:4])
                py.extend([branch.slope, branch.intercept, branch.r_squared])
                theory.extend([case[label + "_slope"], case[label + "_intercept"], 1.0])
            assert np.isfinite(result).all()
            for target in [py, theory]:
                np.testing.assert_allclose(result, target, rtol=2e-10, atol=1e-12)
            print(case["sample"], "auto" if auto else "manual", result[:3],
                  "max vs model / Python / log density",
                  *[float(max(abs(np.subtract(result, v)))) for v in (theory, py)], float(log_delta))


def cells(folder):
    paths = generate(folder / "first")
    copy = generate(folder / "second")
    for key, path in paths.items():
        assert path.read_bytes() == copy[key].read_bytes()
    checks = {"ace": ref.check_ace, "half": ref.check_half, "profiles": ref.check_profiles,
              "full_cycling": ref.check_full, "full_rate": lambda p: ref.check_full(p, rate=True),
              "symmetric": ref.check_symmetric}
    for key, check in checks.items():
        assert check(paths[key]) is None, key
    profiles = ref.read_profiles(paths["profiles"], diameter_mm=12., browse_end=100000)
    routes = [
        ("ace", "aurbach", {}), ("half", "long_ce", {"activation": 0}),
        ("profiles", "cycle_profiles", {"diameter": 12.}),
        ("full_cycling", "full_cycling", {"mass": 10., "formation": 0}),
        ("full_rate", "full_rate", {"mass": 10., "formation": 0}),
        ("symmetric", "symmetric_cycle", {}), ("symmetric", "symmetric_rate", {})]
    for key, route, args in routes:
        out = ref.native(route, paths[key], **args)
        rows = out["tables"][0]["rows"]
        counts = [sum(len(s["x"]) for s in p["series"]) for p in out["plots"]]
        assert rows and counts and all(counts), route
        metrics = [m[1] for m in out["metrics"]]
        print(route, "plot points", counts, "metrics", metrics, "first row", rows[0])
        if key == "profiles":
            table = out["tables"][1]
            print(table["headers"], table["rows"][0])
            for curve, row in zip(profiles.curves, table["rows"], strict=True):
                model = measure_overpotential(curve, profiles.area_cm2)
                expected = [model.plating_mv, model.stripping_mv, model.nucleation_mv,
                            model.dip_mv, model.dip_capacity]
                assert all(v is not None for v in expected)
                np.testing.assert_array_equal(row[3:8], expected)
                np.testing.assert_allclose(row[3:7], [-80, 625, 40, -120], atol=1e-4, rtol=0)
        if key.startswith("full"):
            assert len(counts) == 2 and len(rows) == 3
            assert rows[-1][3:6] == [None] * 3
            for row in rows[:2]:
                np.testing.assert_allclose(row[4:6], [90, 90], atol=1e-5, rtol=0)
            summary = out["tables"][1]["rows"]
            print("summary", summary)
            if key == "full_rate":
                assert [s[4] for s in summary] == [1., 2.]
            else:
                assert metrics[2] == 100
        if key == "symmetric":
            assert len(rows) == 3 and out["tables"][1]["rows"]
            np.testing.assert_allclose([r[6] for r in rows], 315, atol=1e-4, rtol=0)
        if key == "half":
            assert len(rows) == 3
            np.testing.assert_allclose([r[6] for r in rows], 90, atol=1e-5, rtol=0)
        if key == "ace":
            assert abs(metrics[0] - 95) <= 1e-5


def main():
    if not __debug__:
        raise RuntimeError("Assertions required. Run without optimization.")
    ref.ENGINE = EXE
    print(platform.python_version(), np.__version__, hashlib.sha256(EXE.read_bytes()).hexdigest())
    (ROOT / "build").mkdir(exist_ok=True)
    # Force the optional numerical kernels down their Python fallback path.
    compute_native.bind.cache_clear()
    try:
        with patch.object(compute_native, "_library", return_value=None):
            tafel()
            with tempfile.TemporaryDirectory(dir=ROOT / "build") as folder:
                cells(Path(folder))
    finally:
        compute_native.bind.cache_clear()
    for script in ["check_trend_native.py", "check_trend_excel.py", "check_legacy_pending.py"]:
        subprocess.run([sys.executable, HERE / script, EXE], cwd=ROOT, check=True)
    print("Synthetic precision checks passed.")


if __name__ == "__main__":
    main()
