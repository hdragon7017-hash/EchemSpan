"""Native split-NDC transport. All-or-nothing compatibility with the raw reader."""
from datetime import datetime
import re
import struct
import subprocess
from typing import NamedTuple
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile
import zlib

import numpy as np

from symmetric_native import ENGINE, _HIDDEN

# Fixed wire layout in prototype/src/ndax.rs, independent of struct padding.
_HEADER = struct.Struct("<8sQQ")
_VALUES = ("Time", "Voltage", "Current(mA)", "Charge_Capacity(mAh)",
           "Discharge_Capacity(mAh)", "Charge_Energy(mWh)", "Discharge_Energy(mWh)")
_POINT = np.dtype([("Index", "<u4"), ("Step", "<u4"),
                   *((name, "<f4") for name in _VALUES), ("stamp_ms", "<i8"), ("elapsed", "<f8")])
_STEP = np.dtype([(name, "<u4") for name in
                  ("number", "start", "end", "cycle", "program", "state", "flags", "half", "full")]
                 + [("peak", "<f4"), ("current", "<f8"), ("delta", "<f8")])
_FILES = (("data.ndc", 1), ("data_step.ndc", 7), ("data_runInfo.ndc", 18))


class NativeStep(NamedTuple):
    number: int
    start: int
    end: int
    cycle: int
    program: int
    status: str
    flags: int
    half: int
    full: int
    peak: float
    current: float
    delta: float


def _layout(archive):
    names = archive.namelist()
    if len(names) != len(set(names)):
        return None
    version = None
    for name, kind in _FILES:
        with archive.open(name) as stream:
            header = stream.read(4)
        if len(header) != 4 or header[2] not in (11, 14, 16, 17):
            return None
        version = version or header[2]
        if header != bytes((kind, 0, version, 0)):
            return None
    return version


def _auxiliary(archive, version):
    """Vectorize flat auxiliary channels only. Delegate sparse/ambiguous ones."""
    from NewareNDA.dicts import aux_chl_type_columns
    names = [n for n in archive.namelist() if re.search(r"_\d+\.ndc", n)]
    if not names:
        return {}
    if version not in (14, 17) or archive.getinfo("TestInfo.xml").file_size > 4 << 20:
        raise ValueError("unsupported auxiliary layout")
    order = {}
    for name in names:
        match = re.fullmatch(r"data_AUX_(\d+)_(\d+)_(\d+)\.ndc", name)
        if match is None:
            raise ValueError("ambiguous channel")
        order[name] = tuple(map(int, match.groups()))
    info = ET.fromstring(archive.read("TestInfo.xml").decode("gb2312")).find("config/TestInfo")
    channels = [node.attrib for node in info if "Aux" in node.tag] if info is not None else []
    if len(channels) != len(names) or sum(archive.getinfo(n).file_size for n in names) > 64 << 20:
        raise ValueError("incomplete auxiliary metadata")
    result = {}
    for name, meta in zip(sorted(names, key=order.get), channels):
        data = archive.read(name)
        if len(data) % 4096 or len(data) < 8192 or data[:4] != bytes((5, 0, version, 0)):
            raise ValueError("invalid auxiliary channel")
        prefix = aux_chl_type_columns.get(meta.get("ChlType"), "?")
        key = prefix + meta["AuxID"]
        if key in result:
            raise ValueError("duplicate channel")
        values = np.frombuffer(data, "<f4", offset=4096).reshape(-1, 1024)[:, 33:-1]
        result[key] = values.ravel().astype("<f8" if prefix == "?" else "<f4", copy=False)
    return result


def _decode(payload, auxiliary):
    import pandas as pd
    from NewareNDA.dicts import state_dict
    magic, count, n = _HEADER.unpack_from(payload)
    offset = _HEADER.size + count * _POINT.itemsize
    if magic != b"ESFRAME2" or not 0 < n <= count or len(payload) != offset + n * _STEP.itemsize:
        raise ValueError("invalid frame size")
    rows = np.frombuffer(payload, _POINT, count, _HEADER.size)
    summary = np.frombuffer(payload, _STEP, n, offset)
    index, numbers = rows["Index"], rows["Step"]
    starts = np.flatnonzero(numbers[1:] != numbers[:-1]) + 1
    if (index[0] == 0 or (index[1:] <= index[:-1]).any() or numbers[0] == 0
            or (numbers[1:] < numbers[:-1]).any() or summary["start"][0] != 0
            or summary["end"][-1] != count or not np.array_equal(summary["start"][1:], starts)
            or not np.array_equal(summary["end"][:-1], starts)
            or not np.array_equal(summary["number"], numbers[summary["start"]])
            or (summary["cycle"] == 0).any() or (summary["program"] == 0).any()
            or (summary["flags"] > 31).any()
            or any(not np.isfinite(rows[key]).all() for key in _VALUES)
            or any(not np.isfinite(summary[k]).all() for k in ("peak", "current", "delta"))
            or not np.isfinite(rows["elapsed"]).all() or (rows["elapsed"] < 0).any()
            or (rows["elapsed"] > 1e6).any() or (rows["stamp_ms"] < -2147483648000).any() or (rows["stamp_ms"] > 2148483647999).any()):
        raise ValueError("invalid native records")
    steps = tuple(NativeStep(*r[:5], state_dict[r[5]], *r[6:]) for r in summary.tolist())
    counts = (summary["end"] - summary["start"]).astype(np.intp)
    labels = pd.Categorical([step.status for step in steps])
    status = pd.Categorical.from_codes(np.repeat(labels.codes, counts), categories=labels.categories)
    stamps = pd.to_datetime(rows["stamp_ms"].astype("datetime64[ms]").astype("datetime64[us]"),
                            utc=True).tz_convert(datetime.now().astimezone().tzinfo)
    if rows["elapsed"].any():
        stamps = stamps + pd.to_timedelta(rows["elapsed"], unit="s")
    data = {"Index": index, "Cycle": np.repeat(summary["cycle"], counts),
            "Step": numbers, "Step_Index": np.repeat(summary["program"], counts), "Status": status,
            **{k: rows[k] for k in _VALUES}, "Timestamp": stamps}
    for key, values in auxiliary.items():
        if index[-1] > len(values):
            raise ValueError("short auxiliary channel")
        data[key] = values[index - 1]
    return pd.DataFrame(data), steps


def read_frame(path):
    """Return a complete, typed frame and its immutable branch index, or None."""
    if not ENGINE.is_file() or path.suffix != ".ndax":
        return None
    try:
        with ZipFile(path) as archive:
            version = _layout(archive)
            if version is None:
                return None
            auxiliary = _auxiliary(archive, version)
        proc = subprocess.run([str(ENGINE), "--ndax", str(path)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=_HIDDEN, timeout=90)
        return _decode(proc.stdout, auxiliary) if proc.returncode == 0 else None
    except (BadZipFile, OSError, KeyError, ValueError, RuntimeError, OverflowError, EOFError,
            ET.ParseError, struct.error, subprocess.SubprocessError, zlib.error):
        return None



def verify_file(path):
    """Packaged parity probe. Exit 2 for fallback, 3 for a mismatch."""
    import NewareNDA
    from ndax_cache import records
    snapshot = records(path)
    if snapshot.native_steps is None:
        return 2
    reference = NewareNDA.read(str(path), software_cycle_number=False, log_level="CRITICAL")
    return 0 if reference.equals(snapshot.frame()) else 3
