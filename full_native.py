"""Optional in-process full-cell kernels."""
import ctypes as ct
import math

import numpy as np
from compute_native import bind


def points(cycles, mass):
    if not cycles:
        return []
    if len(cycles) < 6:
        return None
    # Keep unusual or non-finite values on the exact Python path.
    try:
        ids = np.array([cycle.instrument_cycle for cycle in cycles], dtype=np.int64)
        d = np.array([cycle.discharge_mah if cycle.discharge_mah is not None else np.nan for cycle in cycles], dtype=np.float64)
        c = np.array([cycle.charge_mah if cycle.charge_mah is not None else np.nan for cycle in cycles], dtype=np.float64)
        if not math.isfinite(mass) or mass == 0 or np.isinf(d).any() or np.isinf(c).any():
            return None
        numbers = np.empty(len(ids), dtype=np.int64)
        capacities = np.empty(len(ids), dtype=np.float64)
        efficiency = np.empty(len(ids), dtype=np.float64)
        pi = ct.POINTER(ct.c_int64)
        pd = ct.POINTER(ct.c_double)
        fn = bind('es_full_points', pi, pd, pd, ct.c_size_t, ct.c_double, pi, pd, pd)
        if fn is None or fn(ids.ctypes.data_as(pi), d.ctypes.data_as(pd), c.ctypes.data_as(pd), len(ids), mass,
                            numbers.ctypes.data_as(pi), capacities.ctypes.data_as(pd), efficiency.ctypes.data_as(pd)):
            return None
        return [(n, cap, None if cycle.charge_mah is None or cycle.charge_mah == 0 else ce, cycle.current_ma)
                for n, cap, ce, cycle in zip(numbers.tolist(), capacities.tolist(), efficiency.tolist(), cycles)
                if cycle.discharge_mah is not None]
    except (OverflowError, ValueError, TypeError):
        return None

def ranges(formal):
    if not formal:
        return []
    if len(formal) < 6:
        return None
    try:
        codes = np.asarray([cycle.program_step for _, cycle in formal], dtype=np.int64)
        starts = np.empty(len(codes), dtype=np.uintp)
        stops = np.empty(len(codes), dtype=np.uintp)
        count = ct.c_size_t()
        pi, ps = ct.POINTER(ct.c_int64), ct.POINTER(ct.c_size_t)
        fn = bind('es_full_ranges', pi, ct.c_size_t, ps, ps, ps)
        if fn is None or fn(codes.ctypes.data_as(pi), len(codes), starts.ctypes.data_as(ps),
                            stops.ctypes.data_as(ps), ct.byref(count)):
            return None
        return [formal[int(starts[i]):int(stops[i])] for i in range(count.value)]
    except (ValueError, TypeError, OverflowError):
        return None


def retention(points):
    if len(points) < 6:
        return None
    try:
        nums = np.asarray([p[0] for p in points], dtype=np.int64)
        caps = np.asarray([p[1] for p in points], dtype=np.float64)
        if not np.isfinite(caps).all():
            return None
        value = ct.c_double()
        indices = np.empty(2, dtype=np.int64)
        pi, pd = ct.POINTER(ct.c_int64), ct.POINTER(ct.c_double)
        fn = bind('es_full_retention', pi, pd, ct.c_size_t, pd, pi)
        if fn is None or fn(nums.ctypes.data_as(pi), caps.ctypes.data_as(pd), len(nums),
                            ct.byref(value), indices.ctypes.data_as(pi)):
            return None
        return int(indices[0]), None if indices[1]<0 else int(indices[1]), value.value
    except (ValueError, TypeError, OverflowError):
        return None


def rate_statistics(blocks, mass):
    """Compute staged metrics in one call, including equal-length recovery windows."""
    pd = ct.POINTER(ct.c_double)
    ps = ct.POINTER(ct.c_size_t)
    fn = bind("es_full_rate", pd, ps, ct.c_size_t, pd, ct.c_size_t, ct.c_double, pd)
    if fn is None or not blocks:
        return None
    currents = np.array([block[0][1].current_ma or 0.0 for block in blocks], dtype=np.float64)
    if not np.isfinite(currents).all():
        return None
    packed, ends = [], []
    for block in blocks:
        packed.extend(c.discharge_mah for _, c in block if c.discharge_mah is not None)
        ends.append(len(packed))
    caps = np.asarray(packed, dtype=np.float64)
    offsets = np.asarray(ends, dtype=np.uintp)
    out = np.empty((len(blocks), 3))
    if fn(currents.ctypes.data_as(pd), offsets.ctypes.data_as(ps), len(blocks),
          caps.ctypes.data_as(pd), len(packed), mass, out.ctypes.data_as(pd)):
        return None
    return [(end-start, avg if end>start else None, int(window) or None,
             None if math.isnan(recovery) else recovery)
            for (avg, window, recovery), start, end in zip(out.tolist(), [0]+ends, ends)]
