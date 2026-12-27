"""Check cycling profile selections against deterministic synthetic data.

Usage: python -B validation/check_profile_selection.py path/to/EchemSpan.exe
The supplied executable is tested through its existing analysis entry point.
"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from synthetic_cells import generate

ROOT = Path(__file__).resolve().parents[1]


def run(exe, route, path, options):
    return subprocess.run(
        [str(exe), "--analyze", route, str(path), json.dumps(options)],
        cwd=ROOT,
        capture_output=True,
        timeout=60,
    )


def analyze(exe, route, path, options):
    result = run(exe, route, path, options)
    assert result.returncode == 0, (
        route, options, result.stderr.decode("utf-8", "replace")
    )
    return json.loads(result.stdout)


def reject(exe, route, path, options):
    result = run(exe, route, path, options)
    assert result.returncode != 0, (route, options, result.stdout)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Supply the executable to test.")
    exe = Path(sys.argv[1]).resolve(strict=True)
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="profile-selection-", dir=build) as temp:
        files = generate(Path(temp) / "fixtures")
        common = {"mass": 10, "formation": 0}
        for route in ("full_cycling", "full_rate"):
            source = files[route]
            # Both fixtures contain two complete cycles and an incomplete third.
            automatic = analyze(exe, route, source, common)
            assert automatic["params"]["profileRanges"] == [[1, 2]]
            valid = analyze(exe, route, source, {**common, "cycles": [1, 2]})
            assert valid["params"]["cycles"] == [1, 2]
            assert valid["params"]["omitted"] == []
            assert len(valid["plots"]) == 2
            assert valid["plots"][1]["grid"] is False
            main_plot = valid["plots"][0]
            if route == "full_cycling":
                assert main_plot["grid"] is False
                assert main_plot["rightLabel"] == "Coulombic efficiency (%)"
            else:
                assert main_plot.get("grid", True) and not main_plot["rightLabel"]
            assert len(valid["plots"][1]["series"]) == 4

            # Mixed, unordered and repeated requests keep the usable curves.
            mixed = analyze(
                exe, route, source, {**common, "cycles": [4, 2, 1, 3, 4, 1]}
            )
            assert mixed["params"]["profileRanges"] == [[1, 2]]
            assert mixed["params"]["cycles"] == [1, 2]
            assert mixed["params"]["omitted"] == [3, 4]
            assert mixed["plots"] == valid["plots"]
            assert mixed["tables"] == valid["tables"]
            assert mixed["metrics"] == valid["metrics"]

            # An empty selection of usable profiles keeps the cycling analysis.
            skipped = analyze(
                exe, route, source, {**common, "cycles": [5, 4, 5]}
            )
            assert skipped["params"]["profileRanges"] == [[1, 2]]
            assert skipped["params"]["cycles"] == []
            assert skipped["params"]["omitted"] == [4, 5]
            assert skipped["plots"] == valid["plots"][:1]
            assert skipped["tables"] == valid["tables"]
            assert skipped["metrics"] == valid["metrics"]

            for cycles in ([0], [-1], [1.5], ["1"], []):
                reject(exe, route, source, {**common, "cycles": cycles})

        source = files["profiles"]
        common = {"activation": 0, "diameter": 12}
        valid = analyze(
            exe, "cycle_profiles", source, {**common, "cycles": [1, 2, 3]}
        )
        assert valid["params"]["profileRanges"] == [[1, 3]]
        assert valid["params"]["cycles"] == [1, 2, 3]
        assert valid["params"]["omitted"] == []
        assert len(valid["plots"]) == 2
        assert len(valid["plots"][0]["series"]) == 6
        mixed = analyze(
            exe, "cycle_profiles", source, {**common, "cycles": [5, 2, 3, 1]}
        )
        assert mixed["params"]["profileRanges"] == [[1, 3]]
        assert mixed["params"]["cycles"] == [1, 2, 3]
        assert mixed["params"]["omitted"] == [5]
        assert mixed["plots"] == valid["plots"]
        assert mixed["tables"] == valid["tables"]
        assert mixed["metrics"] == valid["metrics"]

        skipped = analyze(
            exe, "cycle_profiles", source, {**common, "cycles": [5, 4]}
        )
        assert skipped["params"]["profileRanges"] == [[1, 3]]
        assert skipped["params"]["cycles"] == []
        assert skipped["params"]["omitted"] == [4, 5]
        assert skipped["plots"][0]["series"] == []
        assert skipped["plots"][1:] == valid["plots"][1:]
        assert skipped["tables"] == valid["tables"]
        assert skipped["metrics"] == valid["metrics"]

        # The allowed range applies both to profile selection and displayed range.
        bounded = {**common, "from": 2, "to": 2}
        reference = analyze(exe, "cycle_profiles", source, {**bounded, "cycles": [2]})
        assert reference["params"]["profileRanges"] == [[2, 2]]
        mixed = analyze(
            exe, "cycle_profiles", source, {**bounded, "cycles": [3, 2, 1, 5]}
        )
        assert mixed["params"]["profileRanges"] == [[2, 2]]
        assert mixed["params"]["cycles"] == [2]
        assert mixed["params"]["omitted"] == [1, 3, 5]
        assert mixed["plots"] == reference["plots"]
        assert mixed["tables"] == reference["tables"]
        assert mixed["metrics"] == reference["metrics"]
        for cycles in ([0], [-1], [1.5], ["1"], [], [1, 1]):
            reject(exe, "cycle_profiles", source, {**common, "cycles": cycles})

    print("Synthetic full-cell cycling, full-cell rate and half-cell profile selections passed.")


if __name__ == "__main__":
    main()
