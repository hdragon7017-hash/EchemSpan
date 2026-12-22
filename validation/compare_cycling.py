"""Compare native NDAX snapshots and cycling analyses against NewareNDA.

Run with --full and --half sample paths, plus optional --raw paths. Each option
may be repeated. Timings include reader startup and Python frame construction,
but exclude GUI rendering and export. Experimental files are read only.
"""
import argparse
from pathlib import Path
import statistics
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import NewareNDA
import pandas as pd

import ndax_cache
from cycle_profiles import read_profiles
from full_cell import formal_full_cycles, full_points, read_full_cell
from full_cell_plot import SamplePlot, metric_rows
from full_cell_profiles import read_full_profiles, specific_capacity
from long_cycle_ce import read_sample


def timed(fn):
    start = perf_counter()
    result = fn()
    return result, (perf_counter() - start) * 1000


def equal(a, b, label):
    if a != b:
        raise AssertionError(f'{label}: analysis results differ')


def raw_compare(path, rounds):
    old_times, new_times = [], []
    for _ in range(rounds):
        old, ms = timed(lambda: NewareNDA.read(str(path), software_cycle_number=False, log_level='CRITICAL'))
        old_times.append(ms)
        ndax_cache.clear_cache()
        snap, ms = timed(lambda: ndax_cache.records(path))
        new_times.append(ms)
        if getattr(snap, 'native_steps', None) is None:
            raise AssertionError(f'{path}: native parser did not run')
        pd.testing.assert_frame_equal(old, snap.frame(), check_exact=True, check_categorical=True,
                                      check_dtype=True, check_index_type=True, check_column_type=True)
        count = len(old)
        del old, snap
    print(f'RAW {path.name} rows={count} reference_ms={statistics.median(old_times):.2f} native_ms={statistics.median(new_times):.2f}', flush=True)


def full_result(path):
    results = []
    for rate in (False, True):
        sample = read_full_cell(path, rate=rate)
        view = SamplePlot(sample, 'sample', 10, 0, None, None, 0)
        numbers = tuple(n for n, _ in formal_full_cycles(sample, 0))
        curves = read_full_profiles(view, rate=rate, manual=numbers)
        normalized = [(specific_capacity(curve.charge, 10).tolist(), specific_capacity(curve.discharge, 10).tolist())
                      for curve in curves.curves]
        results.append((sample, full_points(sample, 0, 10), tuple(metric_rows([view], rate=rate)),
                        curves, normalized))
    return results


def half_result(path):
    sample = read_sample(path)
    browser = read_profiles(path, activation_count=sample.activation_count or 0,
                            browse_end=len(sample.cycles))
    cycles = tuple(c.cycle_number for c in browser.curves if c.ce_percent is not None)[:3]
    if not cycles:
        raise AssertionError(f'{path}: no complete half-cell profiles available')
    export = read_profiles(path, activation_count=browser.activation_count, cycles=cycles)
    normalized = [(c.plating.areal_capacity(export.area_cm2), c.stripping.areal_capacity(export.area_cm2))
                  for c in export.curves]
    return sample, browser, export, normalized


def analysis_compare(path, reader, label, rounds):
    old_times, new_times = [], []
    for _ in range(rounds):
        ndax_cache.clear_cache()
        with patch('ndax_native.read_frame', return_value=None):
            old, old_ms = timed(lambda: reader(path))
        ndax_cache.clear_cache()
        new, new_ms = timed(lambda: reader(path))
        if ndax_cache.records(path).native_steps is None:
            raise AssertionError(f'{path}: analysis did not use native parser')
        equal(old, new, label)
        old_times.append(old_ms)
        new_times.append(new_ms)
        count = len(new[0].cycles if label == "HALF" else new[0][0].cycles)
        profiles = len(new[1].curves if label == "HALF" else new[0][3].curves)
        del old, new
    print(f'{label} {path.name} cycles={count} curves={profiles} '
          f'reference_ms={statistics.median(old_times):.2f} '
          f'native_ms={statistics.median(new_times):.2f} exact', flush=True)
    ndax_cache.clear_cache()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('full', 'half', 'raw'):
        parser.add_argument('--' + name, action='append', type=Path, default=[])
    parser.add_argument('--rounds', type=int, default=1)
    args = parser.parse_args()
    if args.rounds < 1 or not (args.full or args.half or args.raw):
        parser.error('provide at least one sample and a positive --rounds')
    paths = list(dict.fromkeys(p.resolve(strict=True) for p in args.full + args.half + args.raw))
    for path in paths:
        raw_compare(path, args.rounds)
    for path in args.full:
        analysis_compare(path.resolve(), full_result, 'FULL', args.rounds)
    for path in args.half:
        analysis_compare(path.resolve(), half_result, 'HALF', args.rounds)


if __name__ == '__main__':
    main()
