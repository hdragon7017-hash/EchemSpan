"""Apparent plating/stripping plateaus and early nucleation dips."""
from dataclasses import dataclass

import numpy as np


PLATEAU_WINDOW = (0.50, 0.75)
DIP_WINDOW_END = 0.35
MIN_DIP_MV = 0.5
METHOD_REFERENCE = "Yan et al., Nature Energy (2016), doi:10.1038/nenergy.2016.10"


@dataclass(frozen=True)
class Overpotential:
    formal_cycle: int
    instrument_cycle: int | None
    activation: bool = False
    plating_mv: float | None = None
    stripping_mv: float | None = None
    nucleation_mv: float | None = None
    dip_mv: float | None = None
    dip_capacity: float | None = None
    issue: str = ""


def _normalized_branch(branch, area):
    capacity = np.asarray(branch.areal_capacity(area), dtype=float)
    voltage = np.asarray(branch.voltage_v, dtype=float) * 1000
    if len(capacity) != len(voltage) or len(capacity) < 3 or not (
        np.isfinite(capacity).all() and np.isfinite(voltage).all()
    ):
        return None
    if capacity[-1] <= 0:
        return None
    return capacity, voltage, np.minimum(np.maximum.accumulate(capacity) / capacity[-1], 1)


def _plateau(data):
    if data is None:
        return None
    _, voltage, fraction = data
    mid = voltage[(fraction >= PLATEAU_WINDOW[0]) & (fraction <= PLATEAU_WINDOW[1])]
    return float(np.median(mid)) if len(mid) >= 3 else None


def _dip(data, plateau):
    if data is None or plateau is None:
        return None
    capacity, voltage, fraction = data
    through_plateau = np.searchsorted(fraction, PLATEAU_WINDOW[1], side="right")
    region = voltage[:through_plateau]
    changes = np.r_[0, np.flatnonzero(np.diff(region)) + 1, len(region)]
    levels = region[changes[:-1]]
    if len(levels) < 3:
        return None
    before = np.maximum.accumulate(levels)[:-2]
    after = np.maximum.accumulate(levels[::-1])[::-1][2:]
    troughs = ((levels[1:-1] < levels[:-2]) & (levels[1:-1] < levels[2:])
               & (np.minimum(before, after) - levels[1:-1] >= MIN_DIP_MV))
    candidates = changes[1:-2][troughs]
    valid = candidates[(fraction[candidates] <= DIP_WINDOW_END) & (voltage[candidates] < 0)
                       & (plateau - voltage[candidates] >= MIN_DIP_MV)]
    if not len(valid):
        return None
    peak = valid[np.argmin(voltage[valid])]
    return float(voltage[peak]), float(capacity[peak])


def measure_overpotential(curve, area, *, activation=False):
    identifiers = (curve.cycle_number, curve.instrument_cycle, activation)
    if curve.ce_percent is None:
        return Overpotential(*identifiers, issue="Incomplete cycle")
    plating = _normalized_branch(curve.plating, area)
    stripping = _normalized_branch(curve.stripping, area)
    plating_mv = _plateau(plating)
    stripping_mv = _plateau(stripping)
    dip = _dip(plating, plating_mv)
    issue = ("Insufficient plateau samples" if plating_mv is None or stripping_mv is None
             else "No resolved early dip" if dip is None else "")
    if dip is None:
        return Overpotential(*identifiers, plating_mv, stripping_mv, issue=issue)
    return Overpotential(*identifiers, plating_mv, stripping_mv,
                         plating_mv - dip[0], dip[0], dip[1], issue)
