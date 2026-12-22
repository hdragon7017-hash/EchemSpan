"""Read-only parity & hot-record timing: pass half-cell and full-cell folders."""
from contextlib import ExitStack
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cycling_native
import full_native
import full_cell as fc
import long_cycle_ce as half
from long_cycle_ce_ranges import suggest_range
from full_cell_plot import SamplePlot, metric_rows, rate_stage_markers
from ndax_cache import records, revision
from compute_native import _library


def check(path, kind, repeat):
    version = revision(path)
    data = records(path, version)
    frame = data.frame()
    program = half._program(path)
    rate = kind == "rate"

    def calculate():
        if kind == "half":
            # Bypass the cached CE summary so both paths process the same steps.
            sample = half._ndax_summary(path, program, frame, version, data.native_steps)
            formal = half.formal_cycles(sample, sample.activation_count or 0)
            return sample, formal, suggest_range(formal), suggest_range(formal, best=True)
        sample = fc.read_full_cell(path, rate=rate)
        plot = SamplePlot(sample, "test", sample.mass_mg or 10., sample.formation or 0, None, None, 0)
        points = fc.full_points(sample, plot.formation, plot.mass_mg)
        metrics = tuple(metric_rows([plot], rate=rate))
        details = rate_stage_markers([(plot, points)]) if rate else fc.capacity_window(points)
        return sample, points, metrics, details

    def attempt():
        try:
            return calculate()
        except half.CEError as exc:
            return str(exc)

    results, elapsed = [None, None], [[], []]
    for trial in range(repeat + 1):
        for legacy in (trial % 2, 1 - trial % 2):
            with ExitStack() as stack:
                if legacy:
                    for module, names in ((cycling_native, ("efficiencies", "formal", "decline")),
                                          (full_native, ("points", "ranges", "retention", "rate_statistics"))):
                        for name in names:
                            stack.enter_context(patch.object(module, name, new=lambda *args: None))
                start = perf_counter()
                result = attempt()
                duration = 1000 * (perf_counter() - start)
                if trial:
                    elapsed[legacy].append(duration)
                results[legacy] = result
    times = [median(group) for group in elapsed]
    assert results[0] == results[1], (path, kind)
    if isinstance(results[0], str):
        print("rejected", path.name, results[0], flush=True)
        return
    cycles = len(results[0][0].cycles)
    print(kind, cycles, *[round(t, 3) for t in reversed(times)], path.name, flush=True)
    return cycles, *times


if __name__ == "__main__":
    if _library() is None:
        raise SystemExit("Build the compute DLL first")
    ce, full = map(Path, sys.argv[1:3])
    for kind, directory in (("half", ce), ("cycling", full), ("rate", full)):
        rows = []
        for path in sorted(directory.glob("*.ndax")):
            if "-CV" in path.name.upper():  # separate voltammetry protocol
                continue
            if kind != "half" and (("倍率" in path.name) != (kind == "rate")):
                continue
            result = check(path, kind, 10)
            if result:
                rows.append(result)
        if rows:
            count, new, old = zip(*rows)
            print("summary", kind, len(rows), sum(count), median(old), median(new), flush=True)
