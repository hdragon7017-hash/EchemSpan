"""Verify embedded single and batch projects against the original serializer."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_tafel_project import ProjectGuiTests, write_project


def check(exe):
    ProjectGuiTests.setUpClass()
    helper = ProjectGuiTests()
    window, _ = helper._window_with_single_and_batch()
    try:
        doc = window.build_project_document()
    finally:
        helper._close_without_saving(window)
    with tempfile.TemporaryDirectory() as tmp:
        def run(data, valid):
            path = write_project(Path(tmp) / "旧项目", data)
            before = path.read_bytes()
            result = subprocess.run([exe, "--legacy-check", path], capture_output=True, timeout=20)
            assert before == path.read_bytes()
            assert (result.returncode == 0) == valid, result.stderr.decode()
            if valid:
                out = json.loads(result.stdout)
                assert out["route"] == "tafel" and out["legacyNotice"]
                import hashlib
                assert out["snapshot"]["digest"] == hashlib.sha256(before).hexdigest()
                if data["batch"]:
                    assert out["snapshot"]["trend"] == data["batch"]["trend_state"]
                    assert out["snapshot"]["rows"][0]["metadata"] == data["batch"]["rows"][0]["metadata"]
                for sample in out["samples"]:
                    assert sample["options"]["bounds"] == [-.06, -.03, .03, .06]
                    assert not Path(sample["path"]).exists()
                return out
        assert len(run(doc, True)["samples"]) == 3
        assert run(dict(doc, active_view="batch"), True)["active"] == 1
        assert len(run(dict(doc, batch=None), True)["samples"]) == 1
        assert len(run(dict(doc, single=None, active_view="batch"), True)["samples"]) == 2
        probe = subprocess.run([exe, "--workspace-probe", "tafel", Path(tmp) / "旧项目.tafelproj"],
                               capture_output=True, check=True, timeout=30)
        report = json.loads(probe.stdout)
        assert report.get("projectMatch") and report["restored"], report.get("error")
        assert abs(report["metrics"][2][1] - .7293781070910785) < 1e-10
        trend = report['trendCheck']
        assert trend['included'] == 2 and trend['excluded'] == 0
        assert trend['groups'] == ['control', 'treated'] and trend['baseline'] == 'control||1'
        assert not trend['overflow'] and trend['vectorBytes'] > 1000
        for keys, value in [
            (("single","data","currents_a",0), .123),
            (("single","result_signature","j0_ma_cm2"), .00001),
            (("batch","rows",0,"status"), "失败"),
            (("batch","rows",1,"result_signature","anodic","count"), 1234),
            (("single","source_snapshot","policy"), "read_file"),
        ]:
            damaged = copy.deepcopy(doc)
            target = damaged
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = value
            run(damaged, False)
    print("Legacy import: 4 project layouts restored, 5 damaged projects rejected, sources unchanged")


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv)>1 else ROOT / "prototype/bin/EchemSpan-Symmetric.exe")
