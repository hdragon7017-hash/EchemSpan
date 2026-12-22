"""Full-cell discharge capacity and Coulombic efficiency from cycler records."""
from dataclasses import dataclass, field
from itertools import groupby
from math import isclose, isfinite
from pathlib import Path
from statistics import median
from struct import unpack

import numpy as np

from i18n import tr
from land_cex import read_cex_steps
from long_cycle_ce import CEError, _field, _program
from ndax_cache import records, revision
from ndax_program import read_ndax_step_xml
from long_cycle_ce_ranges import RangeSuggestion, suggest_points


@dataclass(frozen=True)
class FullCycle:
    instrument_cycle: int
    charge_mah: float | None
    discharge_mah: float | None
    current_ma: float | None
    program_step: int
    charge_step: int | None = None
    discharge_step: int | None = None

    @property
    def efficiency(self) -> float | None:
        if self.charge_mah and self.discharge_mah is not None:
            return 100 * self.discharge_mah / self.charge_mah
        return None


@dataclass(frozen=True)
class FullSample:
    source: Path
    cycles: tuple[FullCycle, ...]
    mass_mg: float | None
    formation: int | None
    source_revision: tuple | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _Branch:
    discharge: bool
    instrument_cycle: int
    program_step: int
    capacity_mah: float | None
    current_ma: float | None
    step_number: int | None = None


def _pair(branches: list[_Branch]) -> tuple[FullCycle, ...]:
    # The programmed sequence may start with charge or discharge. Within a
    # pair, both branches must report the same hardware cycle number.
    if not branches:
        return ()
    first_direction = branches[0].discharge
    groups = []
    pending = []
    for branch in branches:
        if pending and (branch.discharge == first_direction
                        or branch.instrument_cycle != pending[0].instrument_cycle):
            groups.append(pending)
            pending = []
        pending.append(branch)
        if len(pending) == 2:
            groups.append(pending)
            pending = []
    if pending:
        groups.append(pending)
    cycles = []
    for group in groups:
        charge = next((step for step in group if not step.discharge), None)
        discharge = next((step for step in group if step.discharge), None)
        if discharge is not None:
            cycles.append(FullCycle(discharge.instrument_cycle, charge.capacity_mah if charge else None,
                                    discharge.capacity_mah, discharge.current_ma, discharge.program_step,
                                    charge.step_number if charge else None, discharge.step_number))
    return tuple(cycles)


def _formation(cycles: tuple[FullCycle, ...], rate: bool) -> int | None:
    from full_native import ranges
    grouped = ranges(tuple(enumerate(cycles)))
    blocks = ([list(block) for _, block in groupby(cycles, key=lambda c: c.program_step)]
              if grouped is None else [[cycle for _, cycle in block] for block in grouped])
    if len(blocks) == 1:
        return None
    a, b = blocks[:2]
    low, high = a[0].current_ma, b[0].current_ma
    if low and high:
        if len(a) <= 5 and (isclose(low, high, rel_tol=.03) if rate else high > low * 1.3):
            return len(a)
        if rate and high > low * 1.1:
            return 0
    return None


def _native_full_cycles(steps, frame, lookup):
    """Use the same endpoint and signed-current rules as the frame reader."""
    volts = frame["Voltage"].to_numpy()

    def capacity(step):
        if step is None or step.peak < 0:
            return None
        if step.end == len(frame):
            configured = lookup.get(step.program)
            if not configured or configured.voltage_v is None:
                return None
            cutoff = configured.voltage_v
            voltage = volts[step.end - 1]
            closed = (voltage <= cutoff + .015 if step.status.endswith("DChg")
                      else voltage >= cutoff - .015)
            if not closed:
                return None
        return step.peak

    cycles = []
    active = (s for s in steps if s.full)
    for _, pair in groupby(active, key=lambda step: step.full):
        group = tuple(pair)
        discharge = next((s for s in group if s.status.endswith("DChg")), None)
        if discharge is None:
            continue
        charge = next((s for s in group if not s.status.endswith("DChg")), None)
        configured = lookup.get(discharge.program)
        cc = configured.current_ma if configured else None
        # Pandas groupby.median stores the result at the input float32 precision.
        current = abs(cc) if cc else abs(float(np.float32(discharge.current)))
        cycles.append(FullCycle(discharge.cycle, capacity(charge), capacity(discharge),
                                current, discharge.program, charge.number if charge else None,
                                discharge.number))
    return tuple(cycles)


def _frame_cycles(snapshot, frame, supported, lookup):
    branches = []
    # Aggregate once. Read last rows by position, preserving acquisition order
    # and missing values (GroupBy.last would skip them).
    grouped = frame.groupby("Step", sort=False)
    maxima = grouped[["Charge_Capacity(mAh)", "Discharge_Capacity(mAh)"]].max()
    currents = grouped["Current(mA)"].median()
    for step_number, positions in snapshot.step_index().items():
        row = frame.iloc[positions[-1]]
        status = row["Status"]
        if status not in supported:
            continue
        discharge = status.endswith("DChg")
        configured = lookup.get(int(row["Step_Index"]))
        cc = configured.current_ma if configured else None
        current = abs(float(currents.at[step_number]))
        capacity = float(maxima.at[step_number, "Discharge_Capacity(mAh)" if discharge else "Charge_Capacity(mAh)"])
        closed = row.name != frame.index[-1]
        if not closed and configured and configured.voltage_v is not None:
            cutoff = configured.voltage_v
            closed = row["Voltage"] <= cutoff + .015 if discharge else row["Voltage"] >= cutoff - .015
        if not closed or not isfinite(capacity) or capacity < 0:
            capacity = None
        branches.append(_Branch(discharge, int(row["Cycle"]), int(row["Step_Index"]),
                                capacity, abs(cc) if cc else current, int(step_number)))
    return _pair(branches)


def _ndax(source: Path, rate: bool) -> FullSample:
    version = revision(source)

    info = read_ndax_step_xml(source).find("./config/Head_Info")
    scq = _field(info, "SCQ", 1000) if info is not None else None
    program = _program(source)
    lookup = {step.number: step for step in program}
    loops = []
    for step in program:
        if step.kind == 5 and step.loop_start is not None and step.loop_count:
            discharge = next((s for s in program if step.loop_start <= s.number < step.number and s.kind == 2), None)
            if discharge:
                loops.append((step.loop_count, discharge))
    snapshot = records(source, version)
    frame = snapshot.frame()
    supported = {"CC_Chg", "CC_DChg", "CCCV_Chg", "CCCV_DChg"}
    unsupported = sorted({str(status) for status in frame["Status"].unique()
                          if str(status).endswith(("Chg", "DChg"))} - supported)
    if unsupported:
        raise CEError(tr("全电池文件包含尚未适配的工步：{steps}。",
                         "Unsupported full-cell step types: {steps}.").format(steps=", ".join(unsupported)))
    if snapshot.native_steps:
        cycles = _native_full_cycles(snapshot.native_steps, frame, lookup)
    else:
        cycles = _frame_cycles(snapshot, frame, supported, lookup)
    formation = _formation(cycles, rate) if cycles else None
    if len(loops) == 1:
        formation = 0
    elif len(loops) >= 2:
        count, first = loops[0]
        second = loops[1][1]
        if first.current_ma and second.current_ma:
            suspected = (isclose(first.current_ma, second.current_ma, rel_tol=.03) if rate
                         else second.current_ma > first.current_ma * 1.3)
            if 1 <= count <= 5 and suspected and cycles and cycles[0].program_step == first.number:
                formation = count
            elif cycles and cycles[0].program_step in {step.number for _, step in loops[1:]}:
                formation = 0
            elif rate and second.current_ma > first.current_ma * 1.1:
                formation = 0
    return FullSample(source, cycles, scq if scq and scq > 0 else None, formation, version)


def _cex(source: Path, rate: bool) -> FullSample:
    steps = read_cex_steps(source)
    with source.open("rb") as stream:
        stream.seek(28)
        mass = unpack("<f", stream.read(4))[0] * 1000
    starts_discharge = steps[0].plating
    branches = []
    for step in steps:
        # LAND increments the marker at the discharge-to-charge transition.
        # For a discharge-first protocol the charge marker belongs to the
        # preceding discharge. For charge-first they already agree.
        number = step.cycle_marker + (int(step.plating) if starts_discharge else 1)
        capacity = float(step.capacity_mah[-1]) if not step.issue and len(step.capacity_mah) else None
        branches.append(_Branch(step.plating, number, step.program_step, capacity, step.current_ma, step.number))
    cycles = _pair(branches)
    return FullSample(source, cycles, mass if isfinite(mass) and mass > 0 else None,
                      _formation(cycles, rate) if cycles else None)


def read_full_cell(source: Path, *, rate=False) -> FullSample:
    suffix = source.suffix.lower()
    if suffix not in (".ndax", ".cex"):
        raise CEError(tr("请选择 NDAX 或 CEX。", "Choose an NDAX or CEX file."))
    result = _ndax(source, rate) if suffix == ".ndax" else _cex(source, rate)
    if not any(c.discharge_mah is not None for c in result.cycles):
        raise CEError(tr("文件没有已完成的放电记录。", "No completed discharge was found."))
    return result


def formal_full_cycles(sample: FullSample, formation: int):
    origin = sample.cycles[formation].instrument_cycle if formation < len(sample.cycles) else 0
    formal = sample.cycles[formation:]
    numbers = [cycle.instrument_cycle for cycle in formal]
    # Neware may repeat the instrument number when entering a new loop block.
    # Count recorded discharges across that transition, preserving audit IDs.
    if all(a < b for a, b in zip(numbers, numbers[1:])):
        numbers = [number - origin + 1 for number in numbers]
    else:
        numbers = range(1, len(formal) + 1)
    return tuple(zip(numbers, formal))


def full_points(sample: FullSample, formation: int, mass_mg: float):
    from full_native import points
    native = points(sample.cycles[formation:], mass_mg) if formation >= 0 else None
    if native is not None:
        return native
    return [(n, cycle.discharge_mah * 1000 / mass_mg, cycle.efficiency, cycle.current_ma)
            for n, cycle in formal_full_cycles(sample, formation) if cycle.discharge_mah is not None]


def capacity_window(points, *, best=False) -> RangeSuggestion:
    initial = [p[1] for p in points[:5]]
    baseline = median(initial) if initial else 0
    if not baseline:
        return RangeSuggestion(points[-1][0] if points else 0, None, "")
    return suggest_points([(n, capacity / baseline * 100) for n, capacity, _, _ in points], best=best)
