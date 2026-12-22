"""Alternate two local builds over the same eight inputs and check the complete output.

Both programs must have their own matching WebView2Loader.dll beside them.
Measures end-to-end CLI wall time including process startup and JSON encoding.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import time


def measure(args):
    methods = [
        ('tafel', args.tafel), ('aurbach', args.aurbach),
        ('long_ce', args.half), ('cycle_profiles', args.half),
        ('symmetric_cycle', args.symmetric), ('symmetric_rate', args.symmetric),
        ('full_cycling', args.cycling), ('full_rate', args.rate)
    ]
    builds = [args.baseline.resolve(), args.candidate.resolve()]
    if builds[0].samefile(builds[1]):
        raise ValueError("Expected two different builds")
    results = {}
    for method, path in methods:
        times, hashes = [[], []], set()
        for run in range(args.repeat+1):
            for i in (run % 2, 1-run % 2):
                start = time.perf_counter()
                output = subprocess.check_output(
                    [builds[i], '--analyze', method, path.resolve(), '{}'], timeout=150,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                duration = (time.perf_counter()-start)*1000
                assert output
                hashes.add(hashlib.sha256(output).hexdigest())
                if run:
                    times[i].append(duration)
        if len(hashes) != 1:
            raise AssertionError(f'Output differs on {method}')
        old, new = map(statistics.median, times)
        results[method] = dict(baseline_ms=old, release_ms=new, change_pct=100*(new/old-1),
                               samples=times, json_sha256=next(iter(hashes)))
        print(f'{method:18s} {old:.2f} -> {new:.2f} ms  {100*(new/old-1):+.1f}%', flush=True)
    old = sum(v["baseline_ms"] for v in results.values())
    new = sum(v["release_ms"] for v in results.values())
    print(f'Sum of medians: {old:.2f} -> {new:.2f} ms  {100*(new/old-1):+.1f}%')
    if args.report:
        summary = dict(repeats=args.repeat, warmups=1, results=results,
                       sha256=[hashlib.sha256(p.read_bytes()).hexdigest() for p in builds],
                       bytes=[p.stat().st_size for p in builds])
        with args.report.open('x', encoding='utf8') as handle:
            json.dump(summary, handle, indent=2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('baseline', 'candidate', 'tafel', 'aurbach', 'half', 'symmetric', 'cycling', 'rate'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--report', type=Path, help='New JSON file for all timings and hashes')
    parser.add_argument('--repeat', type=int, default=11)
    options = parser.parse_args()
    if options.repeat < 3:
        parser.error('At least three measured repetitions are required')
    measure(options)
