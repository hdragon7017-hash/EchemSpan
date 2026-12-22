"""Representative measured voltage–capacity branches from Li|Cu NDAX tests."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite, pi
from pathlib import Path

import numpy as np

from i18n import tr
from ndax_cache import Records
from half_cell_overpotential import Overpotential, measure_overpotential
from long_cycle_ce import CEError, Cycle, RAW_CYCLING_SUFFIXES, formal_cycles, read_cycling_records
from long_cycle_ce_ranges import suggest_range


@dataclass(frozen=True)
class VoltageBranch:
    step_number: int
    capacity_mah: tuple[float, ...]
    voltage_v: tuple[float, ...]

    def areal_capacity(self, area_cm2: float) -> tuple[float, ...]:
        if not isfinite(area_cm2) or area_cm2 <= 0:
            raise CEError(tr("电极面积必须为正的有限数值。", "Electrode area must be a positive finite number."))
        if not self.capacity_mah:
            return ()
        initial = self.capacity_mah[0]
        return tuple((capacity - initial) / area_cm2 for capacity in self.capacity_mah)


@dataclass(frozen=True)
class CycleProfile:
    cycle_number: int
    instrument_cycle: int | None
    plating: VoltageBranch
    stripping: VoltageBranch
    ce_percent: float | None
    issue: str


@dataclass(frozen=True)
class ProfileAnalysis:
    source: Path
    diameter_mm: float
    area_cm2: float
    activation_count: int
    onset: int | None
    endpoint: int
    current_density: float | None
    capacity_density: float | None
    curves: tuple[CycleProfile, ...]
    unavailable_cycles: tuple[int, ...] = ()
    overpotentials: tuple[Overpotential, ...] = ()
    activation_curves: tuple[CycleProfile, ...] = ()
    first_cycle: int = 1


def electrode_area_cm2(diameter_mm: float) -> float:
    """Calculate the circular electrode area from a diameter in millimetres."""
    if isinstance(diameter_mm, bool):
        raise CEError(tr("极片直径必须是正的有限数值。", "Electrode diameter must be a positive finite number."))
    try:
        diameter = float(diameter_mm)
    except (TypeError, ValueError) as exc:
        raise CEError(tr("极片直径必须是正的有限数值。",
                         "Electrode diameter must be a positive finite number.")) from exc
    if not isfinite(diameter) or not 0 < diameter <= 1000:
        raise CEError(tr("极片直径须大于 0 且不超过 1000 mm。", "Electrode diameter must be above 0 and at most 1000 mm."))
    area = pi * (diameter / 20) ** 2
    if area == 0:
        raise CEError(tr("极片直径太小，无法计算面积。", "The diameter is too small to calculate the area."))
    return area


def _eligible(cycle: Cycle) -> bool:
    return cycle.ce_percent is not None and cycle.deposition_step is not None and cycle.stripping_step is not None


def _select_cycles(available: tuple[int, ...], endpoint: int) -> tuple[int, ...]:
    """Choose up to five evenly spaced actual cycle numbers, anchored at 1 and endpoint."""
    if not available or 1 not in available or endpoint not in available:
        raise CEError(tr("无法选择首圈或终点循环。", "The first or endpoint cycle is unavailable."))
    candidates = tuple(number for number in available if number <= endpoint)
    if len(candidates) <= 5:
        return candidates
    gap = (endpoint - 1) / 4
    # Keep round cycle numbers when they still leave four comparable intervals.
    # Refine the rounding when it would bunch points together.
    quanta = [quantum for limit, quantum in ((400, 100), (150, 50), (30, 10), (30, 5), (1, 1))
              if endpoint >= limit]
    for quantum in quanta:
        targets = [round((1 + gap * index) / quantum) * quantum for index in range(1, 4)]
        anchors = [1, *targets, endpoint]
        if all(.5 * gap <= b - a <= 1.5 * gap for a, b in zip(anchors, anchors[1:])):
            break
    selected = {1, endpoint}
    for target in targets:
        remaining = [number for number in candidates if number not in selected]
        selected.add(min(remaining, key=lambda number: (abs(number - target), number)))
    return tuple(sorted(selected))


class _IndexedBranches:
    """Take contiguous raw branches using Rust's half-open record bounds."""

    def __init__(self, snapshot):
        frame = snapshot.frame()
        self.steps = {s.number: s for s in snapshot.native_steps}
        self.voltage = frame["Voltage"].to_numpy()
        self.charge = frame["Charge_Capacity(mAh)"].to_numpy()
        self.discharge = frame["Discharge_Capacity(mAh)"].to_numpy()

    def complete(self, number, status):
        s = self.steps.get(number)
        return s is not None and s.status == status and s.end - s.start >= 2

    def read(self, number, discharge):
        step = self.steps[number]
        if step.end - step.start < 2:
            raise CEError(tr("工步 {step} 的原始曲线不足两个数据点。",
                             "Step {step} has fewer than two raw curve points.").format(step=number))
        if step.flags & 4:
            raise CEError(tr("工步 {step} 的容量记录出现回退。",
                             "Capacity decreases within step {step}.").format(step=number))
        capacity = self.discharge if discharge else self.charge
        bounds = slice(step.start, step.end)
        return VoltageBranch(number, tuple(capacity[bounds].tolist()), tuple(self.voltage[bounds].tolist()))


def _branch(rows, step_number: int, capacity_column: str) -> VoltageBranch:
    if len(rows) < 2:
        raise CEError(tr("工步 {step} 的原始曲线不足两个数据点。",
                         "Step {step} has fewer than two raw curve points.").format(step=step_number))
    try:
        capacity = rows[capacity_column].to_numpy(dtype=float)
        voltage = rows["Voltage"].to_numpy(dtype=float)
    except (TypeError, ValueError) as exc:
        raise CEError(tr("工步 {step} 的容量或电压存在无效值。",
                         "Step {step} contains invalid capacity or voltage values.").format(step=step_number)) from exc
    if not np.isfinite(capacity).all() or not np.isfinite(voltage).all():
        raise CEError(tr("工步 {step} 的容量或电压存在无效值。",
                         "Step {step} contains invalid capacity or voltage values.").format(step=step_number))
    if np.any(np.diff(capacity) < -1e-5):
        raise CEError(tr("工步 {step} 的容量记录出现回退。",
                         "Capacity decreases within step {step}.").format(step=step_number))
    return VoltageBranch(step_number, tuple(float(v) for v in capacity), tuple(float(v) for v in voltage))


def select_export_profiles(
    browser_analysis: ProfileAnalysis, cycles: tuple[int, ...] | None = None,
) -> ProfileAnalysis:
    """Choose representative or explicit complete profiles from an already read range."""
    by_number = {curve.cycle_number: curve for curve in browser_analysis.curves}
    if cycles is None:
        first = browser_analysis.first_cycle
        available = tuple(sorted(number for number, curve in by_number.items() if curve.ce_percent is not None))
        if first not in available:
            raise CEError(tr("当前范围的首圈不完整，请手动指定导出圈号。",
                             "The start cycle in this range is incomplete. Choose export cycles manually."))
        if browser_analysis.onset is None:
            endpoint = available[-1]
        else:
            endpoint = min(available, key=lambda number: (abs(number - browser_analysis.onset), number))
        offset = first - 1
        selected = tuple(n + offset for n in _select_cycles(tuple(n - offset for n in available), endpoint - offset))
    else:
        if (not cycles or
            any(isinstance(number, bool) or not isinstance(number, int) or number <= 0 for number in cycles) or
            len(set(cycles)) != len(cycles)):
            raise CEError(tr("请提供互不重复的正整数循环号。",
                             "Provide distinct positive cycle numbers."))
        selected = tuple(sorted(cycles))
        missing = [number for number in selected if number not in by_number]
        if missing:
            raise CEError(tr("所选循环 {cycles} 缺少完整沉积／剥离工步，无法绘图。",
                             "Selected cycles {cycles} lack complete plating/stripping steps.").format(
                                 cycles=", ".join(str(number) for number in missing)))
        endpoint = selected[-1]
    return replace(browser_analysis, endpoint=endpoint, curves=tuple(by_number[number] for number in selected))


def read_profiles(
    source: str | Path,
    *,
    diameter_mm: float = 12.0,
    activation_count: int | None = None,
    cycles: tuple[int, ...] | None = None,
    browse_end: int | None = None,
    browse_start: int = 1,
    source_revision: tuple | None = None,
) -> ProfileAnalysis:
    """Read the source file once, pair validated formal cycles, and retain their raw branches."""
    path = Path(source).resolve()
    if not path.is_file() or path.suffix.lower() not in RAW_CYCLING_SUFFIXES:
        raise CEError(tr("请选择包含原始工步记录的新威 NDAX 或蓝电 CEX 文件。",
                         "Choose a Neware NDAX or LAND CEX file with raw step records."))
    if browse_end is not None and (isinstance(browse_end, bool) or not isinstance(browse_end, int) or browse_end < 1):
        raise CEError(tr("浏览末圈须为正整数。", "The browser end cycle must be a positive integer."))
    if browse_end is not None and cycles is not None:
        raise CEError(tr("浏览范围与导出选圈须分开设置。", "Set the browsing range and export cycles separately."))
    if type(browse_start) is not int or browse_start < 1 or (browse_start != 1 and (
        browse_end is None or browse_start > browse_end
    )):
        raise CEError(tr("浏览起始圈须为有效正整数。", "The browser start cycle must be a valid positive integer."))
    area = electrode_area_cm2(diameter_mm)
    diameter = float(diameter_mm)

    sample, frame = read_cycling_records(path, expected=source_revision, indexed=True)
    count = sample.activation_count if activation_count is None else activation_count
    if count is None:
        raise CEError(tr("无法自动确认活化圈数，请手动指定。",
                         "Activation cycles could not be confirmed automatically. Specify the count."))
    formal = formal_cycles(sample, count)
    if not formal:
        raise CEError(tr("活化后没有正式循环。", "There are no formal cycles after activation."))
    indexed = _IndexedBranches(frame) if isinstance(frame, Records) else None
    if indexed is None:
        groups = frame.groupby(["Step", "Status"], observed=True, sort=False).indices

    def has_branches(cycle: Cycle) -> bool:
        if cycle.deposition_step is None or cycle.stripping_step is None:
            return False
        if indexed is not None:
            return (indexed.complete(cycle.deposition_step, "CC_DChg") and
                    indexed.complete(cycle.stripping_step, "CC_Chg"))
        return (len(groups.get((cycle.deposition_step, "CC_DChg"), ())) >= 2
                and len(groups.get((cycle.stripping_step, "CC_Chg"), ())) >= 2)

    eligible = {
        number: cycle for number, cycle in formal
        if has_branches(cycle) and (browse_end is not None or _eligible(cycle))
    }
    suggestion = suggest_range(formal)
    onset = suggestion.onset
    available = tuple(sorted(eligible))
    unavailable = []
    if browse_end is not None:
        endpoint = min(browse_end, formal[-1][0])
        selected = tuple(number for number, _ in formal if browse_start <= number <= endpoint and number in eligible)
        unavailable = [number for number, _ in formal if browse_start <= number <= endpoint and number not in eligible]
    elif cycles is None:
        if 1 not in eligible:
            raise CEError(tr("正式首圈不完整，无法绘制首圈曲线。",
                             "The first formal cycle is incomplete and cannot be plotted."))
        if onset is None:
            endpoint = available[-1]
        else:
            endpoint = min(available, key=lambda number: (abs(number - onset), number))
        selected = _select_cycles(available, endpoint)
    else:
        if (not cycles or
            any(isinstance(number, bool) or not isinstance(number, int) or number <= 0 for number in cycles) or
            len(set(cycles)) != len(cycles)):
            raise CEError(tr("请提供互不重复的正整数循环号。",
                             "Provide distinct positive cycle numbers."))
        selected = tuple(sorted(cycles))
        missing = [number for number in selected if number not in eligible]
        if missing:
            raise CEError(tr("所选循环 {cycles} 缺少完整沉积／剥离工步，无法绘图。",
                             "Selected cycles {cycles} lack complete plating/stripping steps.").format(
                                 cycles=", ".join(str(number) for number in missing)))
        endpoint = selected[-1]

    def read_curve(number, cycle):
        if indexed is not None:
            plating = indexed.read(cycle.deposition_step, True)
            stripping = indexed.read(cycle.stripping_step, False)
        else:
            plating_rows = frame.iloc[groups[(cycle.deposition_step, "CC_DChg")]]
            stripping_rows = frame.iloc[groups[(cycle.stripping_step, "CC_Chg")]]
            plating = _branch(plating_rows, cycle.deposition_step, "Discharge_Capacity(mAh)")
            stripping = _branch(stripping_rows, cycle.stripping_step, "Charge_Capacity(mAh)")
        return CycleProfile(number, cycle.instrument_cycle, plating, stripping, cycle.ce_percent, cycle.issue)

    profiles = []
    for number in selected:
        cycle = eligible[number]
        try:
            profiles.append(read_curve(number, cycle))
        except CEError:
            if browse_end is None:
                raise
            unavailable.append(number)
    overpotentials, activation_curves = [], []
    prefix = len(sample.cycles) - len(formal)
    for number, cycle in enumerate(sample.cycles[:prefix], 1):
        try:
            if not has_branches(cycle):
                raise CEError("Incomplete activation record")
            curve = read_curve(number, cycle)
            activation_curves.append(curve)
            row = measure_overpotential(curve, area, activation=True)
        except CEError:
            row = Overpotential(number, cycle.instrument_cycle, True, issue="Incomplete cycle")
        overpotentials.append(row)
    for curve in profiles:
        overpotentials.append(measure_overpotential(curve, area))
    if unavailable:
        missing = set(unavailable)
        for number, cycle in formal:
            if number in missing:
                overpotentials.append(Overpotential(number, cycle.instrument_cycle, issue="Incomplete cycle"))
    overpotentials.sort(key=lambda row: (not row.activation, row.formal_cycle))
    return ProfileAnalysis(
        path, diameter, area, count, onset, endpoint,
        sample.current_ma / area if sample.current_ma is not None else None,
        sample.target_capacity_mah / area if sample.target_capacity_mah is not None else None,
        tuple(profiles), tuple(sorted(unavailable)), tuple(overpotentials), tuple(activation_curves), browse_start,
    )
