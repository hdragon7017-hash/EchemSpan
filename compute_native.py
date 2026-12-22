"""In-process, optional Rust numerical kernels. Buffers live through each call."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path

import numpy as np

DLL = Path(__file__).resolve().parent / "prototype/bin/echemspan_compute.dll"


@lru_cache(None)
def _library():
    try:
        return ct.CDLL(str(DLL))
    except OSError:
        return None


@lru_cache(None)
def bind(name, *argtypes):
    fn = getattr(_library(), name, None)
    if fn is not None:
        fn.argtypes = argtypes
        fn.restype = ct.c_int
    return fn


_array = np.ctypeslib.ndpointer(dtype=np.float64, ndim=1, flags="C_CONTIGUOUS,ALIGNED")
_mask = np.ctypeslib.ndpointer(dtype=np.uint8, ndim=1, flags="C_CONTIGUOUS,ALIGNED")


def fit(x, y, low, high, sign):
    fn = bind("es_tafel_fit", _array, _array, ct.c_size_t, ct.c_double, ct.c_double, ct.c_int, _array)
    if fn is None or x.ndim != 1 or x.shape != y.shape or x.dtype != np.float64 or y.dtype != np.float64:
        return None
    out = np.empty(4)
    if fn(np.require(x, requirements="CA"), np.require(y, requirements="CA"), x.size, low, high, sign, out) == 0:
        return float(out[0]), float(out[1]), float(out[2]), int(out[3])


def intersection(cathode, anode):
    fn = bind("es_tafel_cross", *([ct.c_double] * 4), _array)
    out = np.empty(3)
    if fn and fn(cathode.slope, cathode.intercept, anode.slope, anode.intercept, out) == 0:
        return tuple(map(float, out))


def candidate(x, y, mask, values, indices, minimum, sign):
    fn = bind("es_tafel_search", _array, _array, _mask, ct.c_size_t, _array, ct.c_size_t,
              ct.c_double, ct.c_int, _array)
    if (fn is None or x.ndim != 1 or x.shape != y.shape or x.shape != mask.shape
            or x.dtype != np.float64 or y.dtype != np.float64):
        return None
    bounds = np.array([(values[i], values[j]) for i in indices for j in indices
                       if j - i + 1 >= minimum], dtype=np.float64).ravel()
    out = np.empty(2)
    if fn(np.require(x, requirements="CA"), np.require(y, requirements="CA"),
          np.require(mask, dtype=np.uint8, requirements="CA"), x.size, bounds, bounds.size,
          max(float(values[-1] - values[0]), np.finfo(float).eps), sign, out) == 0:
        return tuple(map(float, out))
