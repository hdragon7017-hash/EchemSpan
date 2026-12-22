"""Compare native and legacy calculations on supplied CHI and NDAX files, read-only."""
from contextlib import nullcontext
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aurbach_ce as ace
import compute_native
import tafel_analyzer as ta


def run(fn, module, legacy, error, repeats):
    with patch.object(module, "bind", return_value=None) if legacy else nullcontext():
        samples = []
        for _ in range(repeats):
            t = perf_counter()
            try:
                value = fn()
            except error as exc:
                return str(exc), None
            samples.append(1000*(perf_counter()-t))
        return value, median(samples)


def compare(path):
    if path.suffix.lower() == ".ndax":
        def calculate():
            r = ace.process_ndax(path)
            return vars(r), r.ce_percent
        module, error = ace, ace.AurbachError
    else:
        data = ta.load_chi_file(path)
        def calculate():
            ranges = ta.automatic_tafel_ranges(data, 1.13)
            return ranges, ta.analyse_tafel(data, 1.13, *ranges)
        module, error = compute_native, ta.TafelError
    run(calculate, module, False, error, 1)  # populate shared record cache
    native, fast = run(calculate, module, False, error, 5)
    ref, slow = run(calculate, module, True, error, 5)
    if isinstance(ref, str):
        assert native == ref, (path, native, ref)
        print(path.name, "same rejection", ref)
        return
    if module is ace:
        assert native[1] == ref[1]
        for name, value in ref[0].items():
            np.testing.assert_equal(native[0][name], value, err_msg=name)
        detail = (len(native[0]["time_s"]), native[1])
    else:
        assert native[0] == ref[0]
        assert ta.result_matches_signature(native[1], ta.serialise_result_signature(ref[1]))
        np.testing.assert_array_equal(native[1].log_current_density, ref[1].log_current_density)
        detail = (len(data.potentials_v), native[0], abs(native[1].j0_ma_cm2/ref[1].j0_ma_cm2-1))
    print(path.name, detail, "ms (legacy, native)", round(slow, 3), round(fast, 3))


if __name__ == "__main__":
    if compute_native._library() is None or len(sys.argv)<2:
        raise SystemExit("Requires the Rust DLL and paths to CHI TXT or Aurbach NDAX files")
    for item in sys.argv[1:]:
        compare(Path(item))
