"""Batched cycle calculations. None signals use of the reference algorithm."""
import ctypes as ct
from math import nan

import numpy as np

from compute_native import bind

_F64 = np.ctypeslib.ndpointer(dtype=np.float64, ndim=1, flags="C_CONTIGUOUS,ALIGNED")
_I64 = np.ctypeslib.ndpointer(dtype=np.int64, ndim=1, flags="C_CONTIGUOUS,ALIGNED")
_U8 = np.ctypeslib.ndpointer(dtype=np.uint8, ndim=1, flags="C_CONTIGUOUS,ALIGNED")


def efficiencies(pairs, lookup, loops):
    fn = bind("es_half_pairs", _F64, ct.c_size_t, _F64)
    if fn is None or not pairs:
        return None
    allowed = {(loop.deposition.number, loop.stripping.number) for loop in loops}
    if not allowed:
        return None
    rows = []
    for dep, strip in pairs:
        if (dep is None or strip is None or dep.issue or strip.issue
                or (dep.program, strip.program) not in allowed):
            rows.append((nan,) * 14)
            continue
        a, b = lookup.get(dep.program), lookup.get(strip.program)
        if a is None or b is None or a.kind != 2 or b.kind != 1:
            rows.append((nan,) * 14)
            continue
        rows.append((dep.current_ma, dep.capacity_mah, dep.duration_s, dep.last_voltage_v,
                     a.current_ma, a.duration_s, a.voltage_v,
                     strip.current_ma, strip.capacity_mah, strip.duration_s, strip.last_voltage_v,
                     b.current_ma, b.duration_s, b.voltage_v))
    packed = np.asarray(rows, dtype=np.float64).ravel()
    out = np.empty(len(rows))
    if fn(packed, len(rows), out) == 0:
        return out.tolist()


def formal(cycles, skip):
    fn = bind("es_half_formal", _I64, _U8, ct.c_size_t, ct.c_size_t, _I64, ct.POINTER(ct.c_size_t))
    if fn is None or skip > len(cycles) or not cycles:
        return None
    try:
        ids = np.asarray([c.instrument_cycle if c.instrument_cycle is not None else -1
                          for c in cycles], dtype=np.int64)
    except (OverflowError, ValueError, TypeError):
        return None
    if (ids < 0).any() and any(c.instrument_cycle is not None and c.instrument_cycle < 0 for c in cycles):
        return None
    valid = np.asarray([c.ce_percent is not None for c in cycles], dtype=np.uint8)
    out = np.empty_like(ids)
    start = ct.c_size_t()
    if fn(ids, valid, len(ids), skip, out, ct.byref(start)) == 0:
        return tuple(zip(out[:len(ids)-start.value].tolist(), cycles[start.value:]))


def decline(points):
    fn = bind("es_cycle_onset", _I64, _F64, ct.c_size_t, ct.POINTER(ct.c_int64))
    if fn is None or len(points) < 12:
        return None
    try:
        numbers, values = zip(*points)
        ids = np.asarray(numbers, dtype=np.int64)
        y = np.asarray(values, dtype=np.float64)
    except (OverflowError, ValueError, TypeError):
        return None
    out = ct.c_int64()
    if fn(ids, y, len(ids), ct.byref(out)) == 0:
        return out.value  # zero means no confirmed decline
