"""Versioned binary pipes between the desktop workbench and its Rust/Tauri module."""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from zipfile import BadZipFile, ZipFile

import numpy as np

ENGINE = Path(__file__).resolve().parent / "prototype/bin/EchemSpan-Symmetric.exe"
if getattr(sys, "frozen", False) and not ENGINE.is_file():
    ENGINE = Path(sys.executable).resolve().parent.parent / "EchemSpan.exe"
RECORD = np.dtype([("time", "<f4"), ("voltage", "<f4"), ("step", "<u4"), ("program", "<i4")])
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _supported(path):
    # Avoid launching a helper for older or combined NDC layouts.
    with ZipFile(path) as z:
        for name, kind in (("data.ndc", 1), ("data_runInfo.ndc", 18), ("data_step.ndc", 7)):
            with z.open(name) as stream:
                if stream.read(4) != bytes((kind, 0, 17, 0)):
                    return False
    return True


def _decode(payload):
    if len(payload) < 16 or payload[:8] != b"ESNDAX01":
        return None
    n = struct.unpack_from("<Q", payload, 8)[0]
    if n < 2 or len(payload) != 16 + n * RECORD.itemsize:
        return None
    rows = np.frombuffer(payload, dtype=RECORD, offset=16)
    if (not np.isfinite(rows["time"]).all() or not np.isfinite(rows["voltage"]).all()
            or (rows["time"] < 0).any() or (rows["step"] == 0).any() or (rows["program"] <= 0).any()):
        return None
    return rows


def read_records(path):
    """None delegates the entire file to NewareNDA. Never mix partial reads."""
    try:
        if not ENGINE.is_file() or not _supported(path):
            return None
        result = subprocess.run([str(ENGINE), "--records", str(path)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=_HIDDEN, timeout=60)
        return _decode(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, BadZipFile, KeyError, RuntimeError, ValueError, EOFError):
        return None


def snapshot_parts(trace):
    cycles = [dict(number=int(c.number), stage=int(c.stage), time=float(c.time_h),
                   current=None if c.current_ma is None else float(c.current_ma),
                   first=float(c.first_mv), reverse=float(c.reverse_mv)) for c in trace.polarization]
    meta = json.dumps(dict(name=trace.source.name, n=len(trace.time_h), cycles=cycles,
                           skipped=int(trace.skipped_cycles)), allow_nan=False,
                      ensure_ascii=False, separators=(",", ":")).encode()
    yield struct.pack("<Q", len(meta))
    yield meta
    for a in (trace.time_h, trace.voltage_mv):
        yield memoryview(np.ascontiguousarray(a, dtype="<f8")).cast("B")


def show_snapshot(trace):
    """Called off the GUI thread. Keep the frozen bundle alive while the viewer is open."""
    with subprocess.Popen([str(ENGINE), "--snapshot"], stdin=subprocess.PIPE,
                          creationflags=_HIDDEN) as child:
        with child.stdin:
            for chunk in snapshot_parts(trace):
                child.stdin.write(chunk)
        if child.wait() != 0:
            raise OSError("WebView2")


def verify_native(path):
    """Optional end-to-end check for the packaged module, independent of normal startup."""
    from tempfile import TemporaryDirectory
    import ndax_cache
    from symmetric_cycling import read_symmetric
    try:
        ndax_cache.clear_cache()
        version = ndax_cache.revision(path)
        if ndax_cache.symmetric_records(path, version) is None:
            return 2
        trace = read_symmetric(path)
        # Also check the full frame against an independent reference: a
        # full cache entry may itself now have been decoded by Rust.
        import NewareNDA
        reference = NewareNDA.read(str(path), software_cycle_number=False, log_level="CRITICAL")
        if not reference.equals(ndax_cache.records(path, version).frame()):
            return 3
        ref = read_symmetric(path)
        for name in vars(ref):
            if not np.array_equal(getattr(trace, name), getattr(ref, name)):
                return 3
        with TemporaryDirectory() as folder:
            out = Path(folder) / "probe.json"
            subprocess.run([str(ENGINE), "--probe", "--snapshot", str(out)], check=True,
                           input=b"".join(snapshot_parts(trace)), timeout=60, creationflags=_HIDDEN)
            info = json.loads(out.read_bytes())
            if ("error" in info or info["points"] != len(trace.time_h)
                    or info["cycles"] != len(trace.polarization) or info["plotted"] < 2):
                return 4
        return 0
    except Exception:
        return 1
