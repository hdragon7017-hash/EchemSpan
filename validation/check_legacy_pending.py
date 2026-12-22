"""Exercise pending legacy project states using the original serializers, without a GUI."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from tafel_analyzer import analyse_tafel, serialise_parsed_data, serialise_result_signature, validate_experiment_metadata
from tafel_project import make_project_document, read_project, write_project
from test_tafel_analyzer import synthetic_data


def make_project(path):
    """Write a mixed-state project and return its path for integration probes."""
    parsed = synthetic_data((-7.0, -0.1), (8.0, -0.1))
    data = serialise_parsed_data(parsed)
    signature = serialise_result_signature(analyse_tafel(parsed, 1.13))
    pars = {"area_cm2": 1.13, "cathodic_range_v": [-.06, -.03], "anodic_range_v": [.03, .06]}
    def row(status, error, embedded, fit, source):
        return {"source_path": source, "source_snapshot": {"policy": "embedded_snapshot_only", "source_exists_at_save": False, "embedded_sha256": embedded["sha256"] if embedded else None}, "data": copy.deepcopy(embedded), "parameters": copy.deepcopy(pars), "status": status, "error": error, "metadata": validate_experiment_metadata(None, source).as_dict(), "result_signature": copy.deepcopy(fit)}
    rows = [row("成功", "", data, signature, "missing-success.txt"),
            row("待计算", "", data, None, "missing-pending.txt"),
            row("拟合失败", "支路点不足", data, None, "missing-fit.txt"),
            row("导入失败", "源文件不存在", None, None, "synthetic/missing/CON.csv"),
            row("导入失败", "文件无法读取", None, None, "synthetic/missing/CON.csv")]
    single = dict(rows[1], state_version=1)
    single.pop("status"); single.pop("error")
    single["parameters"]["export_range_v"] = [-.1, .1]
    batch = {"state_version": 1, "common_parameters": pars, "plot_range_v": [-.1, .1], "rows": rows, "trend_state": None, "quality_flags": []}
    return write_project(path, make_project_document(single=single, batch=batch, active_view="batch"))


def check(exe):
    with tempfile.TemporaryDirectory() as tmp:
        path = make_project(Path(tmp) / "pending.tafelproj")
        doc = read_project(path)
        def run(project, valid=True):
            write_project(path, project)
            before = path.read_bytes()
            result = subprocess.run([str(exe), "--legacy-check", str(path)], capture_output=True, timeout=30)
            assert path.read_bytes() == before
            assert (result.returncode == 0) == valid, result.stderr.decode(errors="replace")
            if valid:
                out = json.loads(result.stdout)
                assert out["snapshot"]["digest"] == hashlib.sha256(before).hexdigest()
                return out
        out = run(doc)
        samples = out["samples"]
        assert out["active"] == 1 and len(samples) == 6
        assert samples[0]["pending"] == {"status": "待计算", "error": "", "hasData": True}
        assert "pending" not in samples[1]
        for sample, row in zip(samples[2:], doc["batch"]["rows"][1:]):
            assert sample["pending"] == {"status": row["status"], "error": row["error"], "hasData": row["data"] is not None}
        assert len({x["path"] for x in samples}) == len(samples)
        assert all(x["options"]["bounds"] == [-.06, -.03, .03, .06] and x["styles"] for x in samples)
        assert all(Path(s["path"]).suffix == ".txt" for s in samples[-2:])
        assert all(not Path(s["path"]).exists() for s in samples)
        assert [(r["status"], r["error"]) for r in out["snapshot"]["rows"]] == [(r["status"], r["error"]) for r in doc["batch"]["rows"]]
        only = copy.deepcopy(doc); only["single"] = None; only["batch"]["rows"] = only["batch"]["rows"][-2:]
        assert len(run(only)["samples"]) == 2
        only["batch"]["rows"][0]["source_path"] = ""
        assert len(run(only)["samples"]) == 2
        only["batch"]["rows"] = []
        run(only, False)
        for index, key, value in [(1, "status", "成功"), (1, "result_signature", doc["batch"]["rows"][0]["result_signature"]), (3, "status", "待计算"), (3, "result_signature", doc["batch"]["rows"][0]["result_signature"]), (0, "error", "错误"), (0, "result_signature", None)]:
            bad = copy.deepcopy(doc); bad["batch"]["rows"][index][key] = value; run(bad, False)
        for index, key, value in [(1, "sha256", "0" * 64), (0, "sha256", "0" * 64)]:
            bad = copy.deepcopy(doc); bad["batch"]["rows"][index]["data"][key] = value; run(bad, False)
        bad = copy.deepcopy(doc); bad["batch"]["rows"][3]["source_snapshot"]["embedded_sha256"] = "0" * 64; run(bad, False)
        bad = copy.deepcopy(doc); bad["batch"]["rows"][0]["result_signature"]["j0_ma_cm2"] *= 2; run(bad, False)
    print("Pending legacy import: mixed and all-missing projects restored; invalid state, hash and signature rejected; originals unchanged")


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build/native-release/EchemSpan.exe")
