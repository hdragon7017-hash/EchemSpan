"""Import half-cell cycling CE data with traceable step pairing."""

from __future__ import annotations

from i18n import tr

import csv
from dataclasses import dataclass, field
from itertools import groupby
from math import isclose, isfinite
from pathlib import Path
import re
from zipfile import BadZipFile
from xml.etree import ElementTree as ET

import numpy as np
import cycling_native

from land_cex import CexError, CexStep, read_cex_steps
from ndax_cache import records, revision
from ndax_program import read_ndax_step_xml


class CEError(ValueError):
    """A source is unreadable or lacks the information required for CE analysis."""


@dataclass(frozen=True)
class Cycle:
    instrument_cycle: int | None
    deposition_step: int | None
    stripping_step: int | None
    deposition_mah: float | None
    stripping_mah: float | None
    ce_percent: float | None
    issue: str
    deposition_program_step: int | None = None
    stripping_program_step: int | None = None


@dataclass(frozen=True)
class CESample:
    source: Path
    cycles: tuple[Cycle, ...]
    activation_count: int | None
    activation_reason: str
    current_ma: float | None
    target_capacity_mah: float | None
    planned_cycles: int | None
    program_summary: str
    source_revision: tuple | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _ProgramStep:
    number: int
    kind: int
    current_ma: float | None
    duration_s: float | None
    voltage_v: float | None
    loop_start: int | None
    loop_count: int | None


@dataclass(frozen=True)
class _Step:
    number: int
    program: int
    instrument_cycle: int | None
    status: str
    current_ma: float
    capacity_mah: float | None
    duration_s: float
    last_voltage_v: float
    issue: str


@dataclass(frozen=True)
class _Loop:
    start: int
    end: int
    count: int
    deposition: _ProgramStep
    stripping: _ProgramStep


def _field(node, path: str, scale: float = 1.0) -> float | None:
    child = node.find(path)
    if child is None or child.get("Value") is None:
        return None
    value = float(child.get("Value")) / scale
    return value if isfinite(value) else None


def _program(source: Path) -> tuple[_ProgramStep, ...]:
    root = read_ndax_step_xml(source)
    nodes = root.findall("./config/Step_Info/*")
    if not nodes:
        raise CEError(tr('NDAX 缺少测试程序工步，请提供包含工步信息的原始文件。', 'The NDAX file lacks programmed steps. Provide the original file with step information.'))
    steps = []
    for node in nodes:
        limit = "./Limit/"
        number = int(node.attrib["Step_ID"])
        kind = int(node.attrib["Step_Type"])
        loop_start = _field(node, limit + "Other/Start_Step")
        loop_count = _field(node, limit + "Other/Cycle_Count")
        steps.append(_ProgramStep(
            number, kind,
            _field(node, limit + "Main/Curr"),
            _field(node, limit + "Main/Time", 1000),
            _field(node, limit + "Main/Stop_Volt", 10000),
            int(loop_start) if loop_start is not None else None,
            int(loop_count) if loop_count is not None else None,
        ))
    if len({s.number for s in steps}) != len(steps):
        raise CEError(tr('程序工步编号重复，无法可靠识别循环。', 'Program step numbers repeat, so cycles cannot be identified reliably.'))
    return tuple(steps)


def _loops(program: tuple[_ProgramStep, ...]) -> tuple[_Loop, ...]:
    loops = []
    for step in program:
        if step.kind != 5 or not step.loop_start or not step.loop_count or step.loop_count < 1:
            continue
        active = [item for item in program if step.loop_start <= item.number < step.number
                  and item.kind in (1, 2)]
        if len(active) != 2 or [item.kind for item in active] != [2, 1]:
            continue
        loops.append(_Loop(step.loop_start, step.number, step.loop_count, active[0], active[1]))
    return tuple(loops)


def _recorded_steps(frame) -> tuple[_Step, ...]:
    required = ("Index", "Cycle", "Step", "Step_Index", "Status", "Time", "Voltage",
                "Current(mA)", "Charge_Capacity(mAh)", "Discharge_Capacity(mAh)")
    if frame.empty or not set(required).issubset(frame.columns):
        raise CEError(tr('NDAX 缺少记录号、循环号、工步、电流、电压或容量列。', 'The NDAX file lacks record, cycle, step, current, voltage or capacity columns.'))
    columns = {name: frame[name].to_numpy() for name in required}
    try:
        indexes = np.asarray(columns["Index"], dtype=np.int64)
        step_numbers = np.asarray(columns["Step"], dtype=np.int64)
        program_numbers = np.asarray(columns["Step_Index"], dtype=np.int64)
    except (TypeError, ValueError) as exc:
        raise CEError(tr('NDAX 记录号或工步号无效。', 'NDAX record or step numbers are invalid.')) from exc
    if np.any(np.diff(indexes) <= 0) or np.any(step_numbers <= 0) or np.any(program_numbers <= 0):
        raise CEError(tr('NDAX 记录号乱序或工步编号无效。', 'NDAX record numbers are out of order or step numbers are invalid.'))
    statuses = np.asarray(columns["Status"].astype(str))
    bounds = np.r_[0, np.flatnonzero(
        (step_numbers[1:] != step_numbers[:-1]) |
        (program_numbers[1:] != program_numbers[:-1]) |
        (statuses[1:] != statuses[:-1])
    ) + 1, len(frame)]
    steps = []
    for start, end in zip(bounds[:-1], bounds[1:]):
        status = statuses[start]
        if status == "Rest":
            continue
        if status not in ("CC_DChg", "CC_Chg"):
            raise CEError(tr("工步 {step} 为尚未支持的类型 {status}，无法可靠判断沉积与剥离。",
                             "Step {step} has unsupported type {status}; plating and stripping cannot be identified reliably.").format(
                                 step=step_numbers[start], status=status))
        times = np.asarray(columns["Time"][start:end], dtype=float)
        voltages = np.asarray(columns["Voltage"][start:end], dtype=float)
        currents = np.asarray(columns["Current(mA)"][start:end], dtype=float)
        key = "Discharge_Capacity(mAh)" if status == "CC_DChg" else "Charge_Capacity(mAh)"
        capacities = np.asarray(columns[key][start:end], dtype=float)
        issue = []
        if not all(np.isfinite(array).all() for array in (times, voltages, currents, capacities)):
            issue.append(tr('记录含缺失或非有限值', 'Records contain missing or non-finite values'))
        if not np.isfinite(times[0]) or times[0] > 1 or times[0] < -0.1:
            issue.append(tr('缺少工步起始记录', 'The initial step record is missing'))
        if np.isfinite(times).all() and np.any(np.diff(times) < -0.1):
            issue.append(tr('工步时间倒退', 'Step time decreases'))
        if np.isfinite(capacities).all() and np.any(np.diff(capacities) < -1e-5):
            issue.append(tr('工步容量出现回退', 'Step capacity decreases'))
        if int(indexes[end - 1] - indexes[start]) != end - start - 1:
            issue.append(tr('工步记录存在缺号', 'Step records have missing record numbers'))
        capacity = (float(capacities[-1] - capacities[0])
                    if np.isfinite(capacities[[0, -1]]).all() else None)
        if capacity is not None and capacity < -1e-6:
            issue.append(tr('工步容量为负', 'Step capacity is negative'))
        raw_cycle = columns["Cycle"][start]
        try:
            value = float(raw_cycle)
            cycle_number = int(value) if isfinite(value) and value >= 0 and value.is_integer() else None
        except (TypeError, ValueError):
            cycle_number = None
        current = float(np.median(currents)) if np.isfinite(currents).all() else float("nan")
        steps.append(_Step(
            int(step_numbers[start]), int(program_numbers[start]), cycle_number, status,
            current, capacity, float(times[-1]), float(voltages[-1]), "；".join(issue),
        ))
    if not steps:
        raise CEError(tr('NDAX 没有恒流沉积或剥离记录。', 'The NDAX file has no constant-current plating or stripping records.'))
    if any(a.number >= b.number for a, b in zip(steps, steps[1:])):
        raise CEError(tr('实际工步编号重复或乱序，无法可靠配对。', 'Recorded step numbers repeat or are out of order.'))
    return tuple(steps)


def _validate_step(recorded: _Step, configured: _ProgramStep | None, deposition: bool) -> list[str]:
    issues = [recorded.issue] if recorded.issue else []
    if configured is None:
        return issues + [tr('找不到对应的程序工步', 'No matching programmed step')]
    if configured.kind != (2 if deposition else 1):
        issues.append(tr('实测方向与程序工步不一致', 'Recorded direction differs from the programmed step'))
    if configured.current_ma is None or configured.current_ma <= 0 or not isfinite(recorded.current_ma):
        issues.append(tr('恒流设定或记录无效', 'Constant-current setting or record is invalid'))
    elif not isclose(abs(recorded.current_ma), configured.current_ma, rel_tol=0.03, abs_tol=1e-5):
        issues.append(tr('实测电流与程序设定不一致', 'Recorded current differs from the programmed current'))
    if (deposition and recorded.current_ma >= 0) or (not deposition and recorded.current_ma <= 0):
        issues.append(tr('电流方向与沉积／剥离映射不一致', 'Current direction does not match the plating/stripping mapping'))
    if configured.duration_s is not None:
        if not isfinite(recorded.duration_s) or recorded.duration_s < configured.duration_s * 0.99:
            issues.append(tr('工步未达到设定时间', 'The step did not reach the programmed time'))
    elif configured.voltage_v is not None:
        voltage = recorded.last_voltage_v
        if not isfinite(voltage) or (voltage > configured.voltage_v + 0.02 if deposition
                                     else voltage < configured.voltage_v - 0.02):
            issues.append(tr('工步未达到设定截止电压', 'The step did not reach the programmed voltage cutoff'))
    else:
        issues.append(tr('程序缺少可验证的终止条件', 'The program lacks a verifiable termination condition'))
    return issues


def _cycle(deposition: _Step | None, stripping: _Step | None,
           program: dict[int, _ProgramStep], loops: tuple[_Loop, ...]) -> Cycle:
    issues = []
    if deposition is None:
        issues.append(tr('缺少沉积工步', 'Missing plating step'))
    else:
        issues.extend(_validate_step(deposition, program.get(deposition.program), True))
    if stripping is None:
        issues.append(tr('缺少剥离工步', 'Missing stripping step'))
    else:
        issues.extend(_validate_step(stripping, program.get(stripping.program), False))
    if deposition is not None and stripping is not None:
        if not any(deposition.program == loop.deposition.number and stripping.program == loop.stripping.number
                   for loop in loops):
            issues.append(tr('沉积与剥离不属于同一已识别程序循环', 'Plating and stripping do not belong to the same recognized program loop'))
    dep = deposition.capacity_mah if deposition else None
    strip = stripping.capacity_mah if stripping else None
    if dep is None or dep <= 0:
        issues.append(tr('沉积容量缺失或不大于零', 'Plating capacity is missing or not positive'))
    if strip is None or strip < 0:
        issues.append(tr('剥离容量缺失或为负', 'Stripping capacity is missing or negative'))
    efficiency = None
    if not issues:
        efficiency = 100 * strip / dep
        if efficiency > 100:
            issues.append(tr('效率大于 100%，需复核', 'Efficiency exceeds 100%; review'))
    selected = deposition if deposition is not None else stripping
    return Cycle(
        selected.instrument_cycle if selected else None,
        deposition.number if deposition else None,
        stripping.number if stripping else None,
        dep, strip, efficiency, "；".join(dict.fromkeys(issues)),
        deposition.program if deposition else None,
        stripping.program if stripping else None,
    )


def _checked_pairs(pairs, lookup, loops):
    efficiencies = cycling_native.efficiencies(pairs, lookup, loops)
    for i, (dep, strip) in enumerate(pairs):
        ce = efficiencies[i] if efficiencies is not None else None
        if ce is None or not isfinite(ce):
            # Reconstruct all localized issues, including multiple errors per pair.
            yield _cycle(dep, strip, lookup, loops)
            continue
        warning = tr('效率大于 100%，需复核', 'Efficiency exceeds 100%; review') if ce > 100 else ""
        yield Cycle(dep.instrument_cycle, dep.number, strip.number, dep.capacity_mah,
                    strip.capacity_mah, ce, warning, dep.program, strip.program)


def _pair_steps(steps: tuple[_Step, ...], program: tuple[_ProgramStep, ...],
                loops: tuple[_Loop, ...]) -> tuple[Cycle, ...]:
    lookup = {item.number: item for item in program}
    pairs = []
    deposition = None
    for step in steps:
        if step.status == "CC_DChg":
            if deposition is not None:
                pairs.append((deposition, None))
            deposition = step
        else:
            pairs.append((deposition, step))
            deposition = None
    if deposition is not None:
        pairs.append((deposition, None))
    return tuple(_checked_pairs(pairs, lookup, loops))


def _activation(cycles: tuple[Cycle, ...], program: tuple[_ProgramStep, ...],
                loops: tuple[_Loop, ...]) -> tuple[int | None, str, _Loop | None]:
    if not loops:
        return None, tr('程序没有可验证的沉积–剥离循环，需手动确定活化圈数。', 'No verifiable plating–stripping loop was found. Set activation cycles manually.'), None
    formal = loops[-1]
    if len(loops) != sum(step.kind == 5 for step in program):
        return None, tr('程序中存在尚不能识别的循环段，需人工确认活化边界。', 'The program contains unrecognized loops. Confirm the activation boundary.'), formal
    if len(loops) == 1:
        active_before = any(s.kind in (1, 2) and s.number < formal.start for s in program)
        if active_before or any(c.deposition_program_step not in (None, formal.deposition.number)
                                or c.stripping_program_step not in (None, formal.stripping.number)
                                for c in cycles):
            return None, tr('正式循环前存在额外工步，需人工确认活化圈数。', 'Additional steps precede formal cycling. Confirm the activation count.'), formal
        return 0, tr('程序仅有一个沉积–剥离循环，循环前无其他恒流工步。', 'The program contains one plating–stripping loop and no preceding constant-current steps.'), formal
    if len(loops) != 2:
        return None, tr('程序包含多个循环阶段，需人工确认活化和正式循环边界。', 'The program contains multiple cycling stages. Confirm the activation boundary.'), formal
    activation, formal = loops
    a_current, b_current = activation.deposition.current_ma, formal.deposition.current_ma
    if not a_current or not b_current or a_current >= b_current:
        return None, tr('前置循环与正式循环的电流关系不足以自动确认活化。', 'The current settings do not establish an activation boundary automatically.'), formal
    if not all((activation.stripping.current_ma, formal.stripping.current_ma)):
        return None, tr('前置或正式循环缺少剥离电流，需人工确认。', 'A stripping current is missing. Confirm the activation boundary.'), formal
    if not (isclose(a_current, activation.stripping.current_ma, rel_tol=0.03)
            and isclose(b_current, formal.stripping.current_ma, rel_tol=0.03)):
        return None, tr('沉积与剥离的设定电流不一致，需人工确认活化边界。', 'Programmed plating and stripping currents differ. Confirm the activation boundary.'), formal
    initial = [s for s in program if s.kind in (1, 2) and s.number < activation.start]
    if initial:
        return None, tr('首个循环前含额外的恒流工步，需人工确认活化边界。', 'Additional constant-current steps precede the first loop. Confirm the activation boundary.'), formal
    transition = next((i for i, c in enumerate(cycles)
                       if c.deposition_program_step == formal.deposition.number), None)
    if transition is None:
        return None, tr('尚未观察到正式循环起始工步，无法确认活化圈数。', 'The first formal-cycle step was not recorded. Activation count cannot be confirmed.'), formal
    activation_cycles = cycles[:transition]
    valid = all(c.deposition_program_step == activation.deposition.number
                and c.stripping_program_step == activation.stripping.number
                and c.ce_percent is not None for c in activation_cycles)
    if not valid or len(activation_cycles) != activation.count:
        return None, tr("程序设定前置循环 {count} 圈，实测配对或完成情况不一致，需人工确认活化边界。",
                        "The program specifies {count} preliminary cycles, but recorded pairs or completion differ. Confirm the activation boundary.").format(
                            count=activation.count), formal
    if any(c.deposition_program_step not in (None, formal.deposition.number)
           or c.stripping_program_step not in (None, formal.stripping.number)
           for c in cycles[transition:]):
        return None, tr('正式循环期间出现其他程序工步，需人工确认活化边界。', 'Other programmed steps occur during formal cycling. Confirm the activation boundary.'), formal
    return len(activation_cycles), tr(
        "前置工步 {a_dep}/{a_strip} {a_current:g} mA，实测完整 {completed} 圈，程序设定 {planned} 圈；"
        "随后工步 {b_dep}/{b_strip} 为 {b_current:g} mA。",
        "Preliminary steps {a_dep}/{a_strip} at {a_current:g} mA: {completed} complete cycles recorded, "
        "{planned} programmed; subsequent steps {b_dep}/{b_strip} at {b_current:g} mA.",
    ).format(a_dep=activation.deposition.number, a_strip=activation.stripping.number,
             a_current=a_current, completed=len(activation_cycles), planned=activation.count,
             b_dep=formal.deposition.number, b_strip=formal.stripping.number, b_current=b_current), formal


def _read_ndax_with_frame(source: Path, expected=None, *, indexed=False):
    """Read once and return both the paired cycles and their underlying records."""
    try:
        version = revision(source) if expected is None else expected
        program = _program(source)
        snapshot = records(source, version)
        sample = snapshot.half_sample(
            lambda frame: _ndax_summary(source, program, frame, version, snapshot.native_steps))
        return sample, snapshot if indexed and snapshot.native_steps else snapshot.frame()
    except CEError:
        raise
    except (BadZipFile, KeyError, ValueError, TypeError, OSError, ET.ParseError) as exc:
        raise CEError(tr("无法读取 NDAX 工步和记录：{error}", "Could not read NDAX steps and records: {error}").format(error=exc)) from exc


def _native_half_cycles(frame, native, program, loops):
    """Apply program checks and localized findings to Rust's measured pairs."""
    lookup = {item.number: item for item in program}
    times, volts = frame["Time"].to_numpy(), frame["Voltage"].to_numpy()
    messages = (
        (1, tr('缺少工步起始记录', 'The initial step record is missing')),
        (2, tr('工步时间倒退', 'Step time decreases')),
        (4, tr('工步容量出现回退', 'Step capacity decreases')),
        (8, tr('工步记录存在缺号', 'Step records have missing record numbers')),
        (16, tr('工步容量为负', 'Step capacity is negative')),
    )
    pairs = []
    active = (s for s in native if s.half)
    for _, pair in groupby(active, key=lambda s: s.half):
        deposition = stripping = None
        for item in pair:
            issue = "；".join(text for mask, text in messages if item.flags & mask)
            step = _Step(item.number, item.program, item.cycle, item.status, item.current,
                         item.delta, float(times[item.end - 1]), float(volts[item.end - 1]), issue)
            if item.status == "CC_DChg":
                deposition = step
            else:
                stripping = step
        pairs.append((deposition, stripping))
    yield from _checked_pairs(pairs, lookup, loops)


def _ndax_summary(source, program, frame, version, native=None):
    loops = _loops(program)
    if (native and all(s.status in {"CC_Chg", "CC_DChg", "Rest"} for s in native)
            and any(s.half for s in native)):
        cycles = tuple(_native_half_cycles(frame, native, program, loops))
    else:
        # Keep existing unsupported-program and no-active-step diagnostics.
        steps = _recorded_steps(frame)
        cycles = _pair_steps(steps, program, loops)
    activation, reason, formal = _activation(cycles, program, loops)
    if formal is None:
        current = target = planned = None
    else:
        current = formal.deposition.current_ma
        seconds = formal.deposition.duration_s
        target = current * seconds / 3600 if current and seconds else None
        planned = formal.count
    summary = tr(
        "Li‖Cu 接线采用放电沉积、充电剥离。程序中识别到 {loops} 个沉积–剥离循环段；"
        "记录中有 {cycles} 个工步对或不完整对。{reason}",
        "For Li‖Cu, discharge is plating and charge is stripping. The program has {loops} recognized loops; "
        "{cycles} complete or incomplete step pairs were recorded. {reason}",
    ).format(loops=len(loops), cycles=len(cycles), reason=reason)
    return CESample(source, cycles, activation, reason, current, target, planned, summary, version)


def _read_ndax(source: Path) -> CESample:
    return _read_ndax_with_frame(source)[0]


RAW_CYCLING_SUFFIXES = frozenset({".ndax", ".cex"})


def _land_pair(plating: CexStep | None, stripping: CexStep | None) -> Cycle:
    def capacity(step: CexStep | None) -> float | None:
        return float(step.capacity_mah[-1]) if step is not None and len(step.capacity_mah) else None

    dep, strip = capacity(plating), capacity(stripping)
    issues = []
    if plating is None or stripping is None:
        issues.append(tr("沉积–剥离工步未配对", "Incomplete plating–stripping pair"))
    issues.extend(step.issue for step in (plating, stripping) if step is not None and step.issue)
    if dep is not None and dep <= 0:
        issues.append(tr("沉积容量不大于零", "Plating capacity is not positive"))
    ce = 100 * strip / dep if not issues and dep is not None and strip is not None else None
    if ce is not None and ce > 100:
        issues.append(tr("效率大于 100%，需复核", "Efficiency exceeds 100%; review"))
    marker = plating.cycle_marker + 1 if plating is not None else stripping.cycle_marker
    return Cycle(marker, plating.number if plating else None, stripping.number if stripping else None,
                 dep, strip, ce, "；".join(dict.fromkeys(issues)),
                 plating.program_step if plating else None, stripping.program_step if stripping else None)


def _land_activation(cycles: list[Cycle], by_step: dict[int, CexStep]) -> tuple[int | None, float | None, str]:
    complete = tuple(c for c in cycles if c.ce_percent is not None)
    pairs = [(c.deposition_program_step, c.stripping_program_step) for c in complete]
    transitions = [index for index in range(1, len(pairs)) if pairs[index] != pairs[index - 1]]
    if len(transitions) == 1:
        count = transitions[0]
        initial, formal = pairs[0], pairs[count]
        initial_steps = [by_step[c.deposition_step] for c in complete[:count]]
        first_formal_steps = [by_step[c.deposition_step] for c in complete[count:count + 3]]
        durations = [step.duration_s for step in first_formal_steps]
        if (3 <= count <= 5 and len(pairs) >= count + 2 and min(formal) > max(initial)
                and all(c.ce_percent is not None for c in cycles[:count])
                and all(c.instrument_cycle == index for index, c in enumerate(cycles[:count + 1], 1))
                and all(abs(step.voltage_v[-1] - .01) < .002 for step in initial_steps)
                and min(durations) > 0 and max(durations) - min(durations) < max(.5, .001 * max(durations))):
            current = float(np.median([by_step[c.deposition_step].current_ma for c in complete[count:]]))
            return count, current, tr(
                "CEX 前 {count} 圈的沉积终止电压约 0.01 V，随后切换至固定时长的沉积，已识别为活化。",
                "Detected {count} activation cycles ending plating near 0.01 V before the switch to timed plating.",
            ).format(count=count)
    return None, None, tr("CEX 工步未给出明确活化边界，请确认活化圈数。",
                          "The CEX step records do not establish an activation boundary. Confirm the activation count.")


def _read_land_cex(source: Path, *, include_frame=False):
    try:
        steps = read_cex_steps(source)
    except (OSError, CexError) as exc:
        raise CEError(str(exc)) from exc
    cycles = []
    plating = None
    for step in steps:
        if step.plating:
            if plating is not None:
                cycles.append(_land_pair(plating, None))
            plating = step
            continue
        # LAND advances the cycle marker on the charge transition, so
        # stripping uses the following marker relative to its plating step.
        if plating is not None and step.cycle_marker != plating.cycle_marker + 1:
            cycles.append(_land_pair(plating, None))
            plating = None
        cycles.append(_land_pair(plating, step))
        plating = None
    if plating is not None:
        cycles.append(_land_pair(plating, None))
    if not any(c.ce_percent is not None for c in cycles):
        raise CEError(tr("CEX 没有可核实的完整沉积–剥离循环。", "The CEX file has no verifiable plating–stripping cycle."))
    if any(b.instrument_cycle <= a.instrument_cycle for a, b in zip(cycles, cycles[1:])):
        raise CEError(tr("CEX 循环标记重复或回退，无法可靠配对。", "CEX cycle markers repeat or reverse; pairing is ambiguous."))
    by_step = {step.number: step for step in steps}
    activation, current, reason = _land_activation(cycles, by_step)
    summary = tr("蓝电 CEX。放电为沉积，充电为剥离。记录了 {count} 个完整或不完整循环。{reason}",
                 "LAND CEX. Discharge is plating and charge is stripping. Recorded {count} complete or incomplete cycles. {reason}").format(
                     count=len(cycles), reason=reason)
    sample = CESample(source, tuple(cycles), activation, reason, current, None, None, summary)
    if not include_frame:
        return sample
    import pandas as pd

    segments = [step for step in steps if not step.issue and len(step.capacity_mah)]
    frame = pd.DataFrame({
        "Step": np.repeat([step.number for step in segments], [len(step.capacity_mah) for step in segments]),
        "Status": np.repeat(["CC_DChg" if step.plating else "CC_Chg" for step in segments],
                            [len(step.capacity_mah) for step in segments]),
        "Voltage": np.concatenate([step.voltage_v for step in segments]),
        "Discharge_Capacity(mAh)": np.concatenate([step.capacity_mah if step.plating else np.zeros_like(step.capacity_mah) for step in segments]),
        "Charge_Capacity(mAh)": np.concatenate([step.capacity_mah if not step.plating else np.zeros_like(step.capacity_mah) for step in segments]),
    })
    return sample, frame


def read_cycling_records(source: Path, *, expected=None, indexed=False):
    """Profiles can opt into a native Records snapshot instead of a bare frame."""
    if source.suffix.lower() == ".cex":
        return _read_land_cex(source, include_frame=True)
    return _read_ndax_with_frame(source, expected, indexed=indexed)


_CYCLE_NAMES = {"循环序号", "循环号", "循环编号", "循环数", "循环", "cyclenumber",
                "cycleindex", "cycle", "cycleno", "cyclenumberindex"}
_DEPOSITION = ("放电容量", "dischargecapacity", "dischgcapacity", "dchgcapacity")
_STRIPPING = ("充电容量", "chargecapacity", "chgcapacity")
_EFFICIENCY = ("库仑效率", "库倫效率", "充放电效率", "coulombicefficiency", "coulombefficiency",
               "efficiency", "ce")
_UNIT_RE = re.compile(r"(?<![a-z])(mah|uah|μah|µah|ah)(?![a-z])", re.I)


def _normal_header(value: object) -> str:
    return re.sub(r"[\s_:\-（）()\[\]【】.]+", "", str(value).strip().lower())


def _unit(value: str) -> float | None:
    if re.search(r"(?:/|每)\s*(?:cm|mm|g|kg|克|厘米|平方)", value, re.I):
        return None
    matches = {m.group(1).lower() for m in _UNIT_RE.finditer(value)}
    scales = {"ah": 1000.0, "mah": 1.0, "uah": 0.001, "μah": 0.001, "µah": 0.001}
    return scales[matches.pop()] if len(matches) == 1 else None


def _header_map(row: tuple | list) -> dict[str, tuple[int, float]]:
    found = {}
    for i, value in enumerate(row):
        if value is None:
            continue
        raw = str(value).strip()
        normalized = _normal_header(raw)
        field, scale = None, None
        if normalized in _CYCLE_NAMES:
            field, scale = "cycle", 1.0
        elif any(name in normalized for name in _DEPOSITION):
            field, scale = "deposition", _unit(raw)
        elif any(name in normalized for name in _STRIPPING):
            field, scale = "stripping", _unit(raw)
        elif normalized in _EFFICIENCY or normalized in ("ce%", "ce％") or any(
            name in normalized for name in _EFFICIENCY[:-1]
        ):
            field, scale = "efficiency", 1.0 if "%" in raw or "％" in raw else None
        if field and scale is not None:
            if field in found:
                raise CEError(tr("循环表存在多个 {field} 列，请提供唯一列。",
                                 "The cycle table has multiple {field} columns. Provide a unique column.").format(field=field))
            found[field] = (i, scale)
    return found


def _number(value: object, allow_percent: bool = False) -> float | None:
    if value is None or str(value).strip() in ("", "--", "-", "—"):
        return None
    if isinstance(value, str):
        text = value.strip()
        if allow_percent and text.endswith(("%", "％")):
            text = text[:-1].strip()
        try:
            value = float(text)
        except ValueError:
            return None
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def _table_sections(source: Path) -> list[tuple[str, list[list[object]]]]:
    if source.suffix.lower() == ".csv":
        raw = source.read_bytes()
        encodings = ("utf-16", "utf-8-sig", "gb18030") if raw.startswith((b"\xff\xfe", b"\xfe\xff")) \
            else ("utf-8-sig", "gb18030")
        for encoding in encodings:
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise CEError(tr('无法识别 CSV 字符编码，请导出为 UTF-8 或 GB18030。', 'Unsupported CSV encoding. Export as UTF-8 or GB18030.'))
        return [(source.name, list(csv.reader(text.splitlines())))]
    from openpyxl import load_workbook
    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        def displayed_value(cell):
            value = cell.value
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                format_code = re.sub(r'"[^"]*"|\\.', '', cell.number_format or "")
                if "%" in format_code:
                    return f"{value * 100:.15g}%"
            return value

        return [(sheet.title, [[displayed_value(cell) for cell in row] for row in sheet.iter_rows()])
                for sheet in workbook.worksheets]
    finally:
        workbook.close()


def _read_table(source: Path) -> CESample:
    sections = []
    for name, rows in _table_sections(source):
        for position, row in enumerate(rows[:100]):
            candidate = _header_map(row)
            if "cycle" in candidate and ("efficiency" in candidate or
                                          {"deposition", "stripping"}.issubset(candidate)):
                sections.append((name, rows, candidate, position + 1))
                break
    if not sections:
        raise CEError(tr('循环表需包含循环序号及明确单位的充电/放电容量列，或明确为百分数的效率列。', 'The cycle table needs a cycle number and capacity columns with units, or an efficiency column explicitly in percent.'))
    if len(sections) > 1:
        raise CEError(tr('工作簿包含多个循环汇总工作表，请导出需要分析的单个工作表。', 'The workbook contains multiple cycle summaries. Export the intended worksheet separately.'))
    sheet_name, rows, headers, start = sections[0]
    cycles = []
    for row in rows[start:]:
        def cell(key):
            if key not in headers:
                return None
            index, scale = headers[key]
            value = _number(row[index], key == "efficiency") if index < len(row) else None
            return value * scale if value is not None else None
        raw_number = cell("cycle")
        if raw_number is None:
            if not any(value is not None and str(value).strip() for value in row):
                continue
            raise CEError(tr("循环表第 {row} 行的循环号缺失或无效。",
                             "The cycle number on table row {row} is missing or invalid.").format(row=start + len(cycles) + 1))
        if raw_number < 0 or not raw_number.is_integer():
            raise CEError(tr('循环序号必须是非负整数。', 'Cycle numbers must be non-negative integers.'))
        dep, strip, ce = cell("deposition"), cell("stripping"), cell("efficiency")
        issues = []
        if dep is not None and strip is not None:
            if dep <= 0:
                issues.append(tr('沉积容量不大于零', 'Plating capacity is not positive'))
                ce = None
            elif strip < 0:
                issues.append(tr('剥离容量为负', 'Stripping capacity is negative'))
                ce = None
            else:
                computed = 100 * strip / dep
                if ce is not None and abs(ce - computed) > max(0.05, abs(computed) * 0.001):
                    issues.append(tr('效率列与容量比不一致，已按实测容量计算', 'Efficiency differs from the capacity ratio; using measured capacities'))
                ce = computed
        elif ce is None:
            issues.append(tr('容量或效率缺失', 'Capacity or efficiency is missing'))
        elif dep is not None or strip is not None:
            issues.append(tr('一侧容量缺失，使用导出效率', 'One capacity is missing; using exported efficiency'))
        if ce is not None and ce < 0:
            issues.append(tr('效率为负', 'Efficiency is negative'))
            ce = None
        if ce is not None and ce > 100:
            issues.append(tr('效率大于 100%，需复核', 'Efficiency exceeds 100%; review'))
        cycles.append(Cycle(int(raw_number), None, None, dep, strip, ce, "；".join(issues)))
    if not cycles:
        raise CEError(tr('循环表没有有效循环行。', 'The cycle table contains no valid rows.'))
    return CESample(
        source, tuple(cycles), None, tr('循环汇总表未提供原始工步，请手动确认活化圈数。', 'The cycle summary lacks raw steps. Confirm the activation count manually.'),
        None, None, None,
        tr("官方导出的循环汇总表 {sheet}。若提供容量，充电容量视为剥离，放电容量视为沉积，"
           "单位换算为 mAh；仅有效率列时使用表内百分数。",
           "Official cycle summary {sheet}. Charge is treated as stripping, discharge as plating and capacities are converted to mAh. "
           "When only efficiency is available, its listed percentage is used.").format(sheet=sheet_name)
    )


def read_sample(path: str | Path) -> CESample:
    source = Path(path).resolve()
    if not source.is_file():
        raise CEError(tr("文件不存在或不可读：{source}", "File not found or unreadable: {source}").format(source=source))
    suffix = source.suffix.lower()
    try:
        if suffix == ".ndax":
            return _read_ndax(source)
        if suffix == ".cex":
            return _read_land_cex(source)
        if suffix in (".csv", ".xlsx"):
            return _read_table(source)
    except CEError:
        raise
    except (OSError, ValueError, TypeError, UnicodeError, BadZipFile) as exc:
        raise CEError(tr("读取数据文件失败：{error}", "Could not read data file: {error}").format(error=exc)) from exc
    raise CEError(tr('请选择新威 NDAX、蓝电 CEX 或 CSV／XLSX 循环汇总表。', 'Choose a Neware NDAX, LAND CEX or CSV/XLSX cycle summary.'))


def formal_cycles(sample: CESample, activation_count: int) -> tuple[tuple[int, Cycle], ...]:
    if isinstance(activation_count, bool) or not isinstance(activation_count, int) or activation_count < 0:
        raise CEError(tr('活化圈数必须是非负整数。', 'Activation cycles must be a non-negative integer.'))
    selected = cycling_native.formal(sample.cycles, activation_count)
    if selected is not None:
        return selected
    start = 0
    if activation_count:
        completed = 0
        for i, cycle in enumerate(sample.cycles):
            if cycle.ce_percent is not None:
                completed += 1
                if completed == activation_count:
                    start = i + 1
                    break
        if completed < activation_count:
            raise CEError(tr('指定的活化圈数超过记录中可核实的完整循环数。', 'The activation count exceeds the verified complete cycles.'))
    formal = sample.cycles[start:]
    if not formal:
        return ()
    numbers = [cycle.instrument_cycle for cycle in formal]
    if (all(number is not None for number in numbers)
            and all(left < right for left, right in zip(numbers, numbers[1:]))):
        first = numbers[0]
        return tuple((number - first + 1, cycle) for number, cycle in zip(numbers, formal))
    return tuple(enumerate(formal, 1))
