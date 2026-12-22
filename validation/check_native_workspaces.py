"""Differential checks for the independent Rust workspaces using explicitly supplied input files."""
import json
from pathlib import Path
import subprocess
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from symmetric_native import ENGINE
import tafel_analyzer as tafel
import full_cell as fc
import full_cell_plot as fp
from full_cell_profiles import read_full_profiles, specific_capacity
from long_cycle_ce import read_sample, formal_cycles, CEError
from long_cycle_ce_ranges import suggest_range
from cycle_profiles import read_profiles
from aurbach_ce import process_ndax, AurbachError
from symmetric_cycling import read_symmetric
from symmetric_polarization import polarization_results


def native(route, path, **options):
    proc = subprocess.run([ENGINE, "--analyze", route, path, json.dumps(options)], capture_output=True,
                          timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode:
        raise ValueError(proc.stderr.decode(errors="replace"))
    return json.loads(proc.stdout)


def exact(series, x, y):
    np.testing.assert_array_equal(series["x"], x)
    np.testing.assert_array_equal(series["y"], y)


def check_tafel(path):
    data = tafel.load_chi_file(path)
    bounds = tafel.automatic_tafel_ranges(data, 1.0)
    for automatic in (True, False):
        out = native("tafel", path, auto=automatic, bounds=sum(bounds, ()), area=1.0)
        ref = tafel.analyse_tafel(data, 1.0, *bounds)
        assert out["params"]["bounds"] == list(sum(bounds, ()))
        np.testing.assert_allclose([m[1] for m in out["metrics"]],
                                   [ref.equilibrium_potential_v, ref.log_j0, ref.j0_ma_cm2], rtol=2e-10, atol=1e-12)
        for fit, row in zip((ref.cathodic, ref.anodic), out["tables"][1]["rows"], strict=True):
            np.testing.assert_allclose(row[1:5], [fit.slope, fit.intercept, fit.r_squared, fit.count], rtol=2e-10, atol=1e-12)
        results = np.array(out["tables"][0]["rows"])
        np.testing.assert_array_equal(results[:, 0], data.potentials_v)
        np.testing.assert_array_equal(results[:, 1], data.currents_a)
        np.testing.assert_allclose(results[:, 2], ref.log_current_density, rtol=0, atol=1e-14)


def check_ace(path):
    try:
        ref = process_ndax(path)
    except AurbachError:
        try:
            native("aurbach", path)
        except ValueError:
            return "both rejected"
        raise AssertionError("accepted incomplete Aurbach")
    out = native("aurbach", path)
    assert [m[1] for m in out["metrics"]] == [ref.ce_percent, ref.qt_mah, ref.qc_mah, ref.qs_mah, ref.cycles]
    exact(out["plots"][0]["series"][0], ref.time_s / 3600, ref.voltage_v)


def check_half(path):
    sample = read_sample(path)
    out = native("long_ce", path, activation=sample.activation_count or 0)
    formal = formal_cycles(sample, sample.activation_count or 0)
    for (n, c), row in zip(formal, out["tables"][0]["rows"], strict=True):
        assert row[:7] == [n, c.instrument_cycle, c.deposition_step, c.stripping_step, c.deposition_mah,
                           c.stripping_mah, c.ce_percent], (n, row, c)
    if sample.activation_count is not None:
        assert native("long_ce", path)["params"]["activation"] == sample.activation_count
    assert out["metrics"][3][1] == suggest_range(formal).onset


def check_profiles(path):
    ref = read_profiles(path, diameter_mm=12., browse_end=100000)
    out = native("cycle_profiles", path, diameter=12.)
    series = out["plots"][0]["series"]
    assert len(series) == len(ref.curves)*2
    for i, curve in enumerate(ref.curves):
        for k, branch in enumerate((curve.stripping, curve.plating)):
            exact(series[2*i+k], branch.areal_capacity(ref.area_cm2), branch.voltage_v)


def check_full(path, rate=False):
    route = "full_rate" if rate else "full_cycling"
    try:
        sample = fc.read_full_cell(path, rate=rate)
    except CEError:
        try:
            native(route, path, mass=10., formation=0)
        except ValueError:
            return "both rejected"
        raise AssertionError("accepted missing discharge")
    out = native(route, path, mass=10., formation=0)
    plot = fp.SamplePlot(sample, "sample", 10., 0, None, None, 0)
    formal = fc.formal_full_cycles(sample, 0)
    for (n, c), row in zip(formal, out["tables"][0]["rows"], strict=True):
        assert row == [n, c.instrument_cycle, c.charge_mah, c.discharge_mah,
                       c.discharge_mah*1000/10 if c.discharge_mah is not None else None,
                       c.efficiency, c.current_ma, c.program_step], (row, c)
    for expected, row in zip(fp.metric_rows([plot], rate=rate), out["tables"][1]["rows"], strict=True):
        assert list(expected[1:]) == row[1:], (expected, row)
    try:
        reference = read_full_profiles(plot, rate=rate)
    except CEError:
        assert len(out["plots"]) == 1
        return
    assert [c.number for c in reference.curves] == out["params"]["cycles"]
    for i, curve in enumerate(reference.curves):
        for j, branch in enumerate((curve.charge, curve.discharge)):
            exact(out["plots"][1]["series"][2*i+j], specific_capacity(branch,10.), branch.voltage_v)


def check_symmetric(path):
    try:
        ref = read_symmetric(path)
    except CEError:
        for route in ("symmetric_cycle", "symmetric_rate"):
            try:
                native(route, path)
            except ValueError as e:
                if "未发现恒流充放电循环程序" not in str(e):
                    raise
            else:
                raise AssertionError("invalid program accepted")
        return "both rejected"
    for route in ("symmetric_cycle", "symmetric_rate"):
        out = native(route, path)
        exact(out["plots"][0]["series"][0], ref.time_h, ref.voltage_mv)
        for c, row in zip(ref.polarization, out["tables"][0]["rows"], strict=True):
            assert row == [c.number, c.stage, c.time_h, c.current_ma, c.first_mv, c.reverse_mv, c.polarization_mv]
        stages, alerts = polarization_results(ref.polarization)
        np.testing.assert_allclose(out["tables"][1]["rows"], stages, rtol=1e-14, atol=1e-13)
        assert out["tables"][2]["rows"] == [list(row) for row in alerts]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", choices=("tafel", "half", "ace", "profiles", "full_cycling", "full_rate", "symmetric"))
    parser.add_argument("files", nargs="+", type=Path, help="Explicit input files for the selected route")
    args = parser.parse_args()
    checks = {"tafel": check_tafel, "half": check_half, "ace": check_ace,
              "profiles": check_profiles, "symmetric": check_symmetric,
              "full_cycling": lambda path: check_full(path, rate=False),
              "full_rate": lambda path: check_full(path, rate=True)}
    failures = 0
    for path in args.files:
        try:
            status = checks[args.route](path)
            print(status or "matched", path.name, flush=True)
        except Exception as e:
            failures += 1
            print("FAIL", path.name, type(e).__name__, str(e)[:180], flush=True)
    sys.exit(int(bool(failures)))
